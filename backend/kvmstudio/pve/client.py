"""The HTTPS API of a Proxmox VE server.

Nothing is sent before the certificate of the server is accepted: it is signed
by an authority this computer trusts, or it is exactly the one the user
accepted (Proxmox VE makes its own by default).
"""

from __future__ import annotations

import contextlib
import hashlib
import http.client
import json
import re
import secrets
import socket
import ssl
import threading
import time
import zlib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from ..errors import ApiException

DEFAULT_PORT = 8006
TIMEOUT = 20.0
CHUNK = 256 * 1024
# A ticket lasts two hours; it is renewed well before.
RENEW_AFTER = 3600.0
MAX_ANSWER = 32 * 1024 * 1024
# A server that stops answering while it works is waited for this long.
TASK_SILENCE_S = 120.0
_TASK_POLL = 1.0
# Lines at the end of the log of a task where its progress is looked for.
_LOG_TAIL = 20
_PERCENT_RE = re.compile(r"(\d{1,3}(?:\.\d+)?) ?%")
_USER_RE = re.compile(r"^[^\s:/@!]+@[A-Za-z][A-Za-z0-9.\-_]+(![A-Za-z][A-Za-z0-9.\-_]*)?$")

Params = dict[str, Any]


def full_username(name: str) -> str:
    """name@realm, the Linux accounts of the server (pam) when no realm is given."""
    name = name.strip()
    if "@" not in name:
        name += "@pam"
    if not _USER_RE.match(name):
        raise ApiException(422, "pve.bad_username", f"invalid user name: {name}")
    return name


def fingerprint(pem: str) -> str:
    """SHA-256 of a certificate, written as the web interface of the server does."""
    digest = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest().upper()
    return ":".join(digest[i : i + 2] for i in range(0, len(digest), 2))


def tls_context(certificate: str | None) -> ssl.SSLContext:
    """Trusts certificate alone, or the authorities of this computer when None."""
    if certificate is None:
        return ssl.create_default_context()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    # Pinned: the name does not matter, only that very certificate is accepted.
    context.check_hostname = False
    context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    context.load_verify_locations(cadata=certificate)
    return context


def _task_path(upid: str) -> str:
    return f"/nodes/{quote(upid.split(':')[1])}/tasks/{quote(upid, safe='')}"


def unreachable(host: str, port: int, exc: Exception) -> ApiException:
    return ApiException(503, "pve.unreachable", f"{host}:{port}: {exc}")


def check_certificate(host: str, port: int, certificate: str | None) -> str | None:
    """None when the server is trusted, else the certificate it shows (PEM)."""
    try:
        with (
            socket.create_connection((host, port), TIMEOUT) as raw,
            tls_context(certificate).wrap_socket(raw, server_hostname=host),
        ):
            return None
    except ssl.SSLCertVerificationError:
        pass
    except (OSError, UnicodeError) as exc:
        raise unreachable(host, port, exc) from exc
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE  # only read, nothing is sent
    try:
        with (
            socket.create_connection((host, port), TIMEOUT) as raw,
            context.wrap_socket(raw, server_hostname=host) as tls,
        ):
            shown = tls.getpeercert(binary_form=True)
    except OSError as exc:
        raise unreachable(host, port, exc) from exc
    if not shown:
        raise ApiException(502, "pve.bad_answer", f"{host}:{port} shows no certificate")
    return ssl.DER_cert_to_PEM_cert(shown)


class PveClient:
    """One signed in user of one server. Every call opens its own connection."""

    # False through a Datacenter Manager, that hands on only some calls (see pdm.py).
    direct = True

    def __init__(
        self, host: str, port: int, username: str, secret: str, certificate: str | None
    ) -> None:
        self.host, self.port, self.username = host, port, username
        # Kept in memory only: signs in again when the ticket is lost, and
        # opens the SSH connection a download needs.
        self.secret = secret
        self.certificate = certificate
        self.tls = tls_context(certificate)
        self._ticket: str | None = None
        self._csrf = ""
        self._since = 0.0
        self._lock = threading.Lock()

    @property
    def is_token(self) -> bool:
        return "!" in self.username

    # Signing in

    def login(self, otp: str | None = None) -> None:
        if self.is_token:
            self.get("/version")  # a wrong token is refused here
            return
        answer = self._sign_in({"username": self.username, "password": self.secret})
        if answer.get("NeedTFA"):
            if not otp:
                raise ApiException(409, "pve.otp_required", "A verification code is needed")
            answer = self._sign_in(
                {
                    "username": self.username,
                    "tfa-challenge": answer["ticket"],
                    "password": f"totp:{otp.strip()}",
                }
            )
        self._keep(answer)

    def _sign_in(self, form: Params) -> dict[str, Any]:
        try:
            answer = self._call("POST", "/access/ticket", form, {})
        except ApiException as exc:
            if exc.code == "pve.signed_out":
                raise ApiException(403, "pve.login_failed", exc.detail) from exc
            raise
        if not isinstance(answer, dict) or not answer.get("ticket"):
            raise ApiException(502, "pve.bad_answer", "no ticket in the answer")
        return answer

    def _keep(self, answer: dict[str, Any]) -> None:
        self._ticket = str(answer["ticket"])
        self._csrf = str(answer.get("CSRFPreventionToken", ""))
        self._since = time.monotonic()

    def headers(self) -> dict[str, str]:
        """What proves who calls, renewed when it gets old."""
        if self.is_token:
            return {"Authorization": f"PVEAPIToken={self.username}={self.secret}"}
        with self._lock:
            if self._ticket is None:
                return {}
            if time.monotonic() - self._since > RENEW_AFTER:
                try:
                    # A valid ticket stands for the password, without a second factor.
                    form = {"username": self.username, "password": self._ticket}
                    self._keep(self._sign_in(form))
                except ApiException as exc:
                    if exc.code != "pve.login_failed":
                        raise
                    # Expired meanwhile: the call is refused, then signs in again.
            return {
                "Cookie": f"PVEAuthCookie={quote(self._ticket, safe='')}",
                "CSRFPreventionToken": self._csrf,
            }

    # Calls

    def get(self, path: str, **params: Any) -> Any:
        return self._signed_call("GET", path, params).get("data")

    def post(self, path: str, params: Params | None = None) -> Any:
        return self._signed_call("POST", path, params or {}).get("data")

    def put(self, path: str, params: Params) -> Any:
        return self._signed_call("PUT", path, params).get("data")

    def delete(self, path: str, **params: Any) -> Any:
        return self._signed_call("DELETE", path, params).get("data")

    def request(self, method: str, path: str, params: Params | None = None) -> Any:
        """For the plugins: any call of the API."""
        return self._signed_call(method, path, params or {}).get("data")

    def _connection(self, timeout: float = TIMEOUT) -> http.client.HTTPSConnection:
        return http.client.HTTPSConnection(self.host, self.port, timeout=timeout, context=self.tls)

    def answer(self, method: str, path: str, **params: Any) -> dict[str, Any]:
        """The whole answer: some calls say more than their data."""
        return self._signed_call(method, path, params)

    def _signed_call(self, method: str, path: str, params: Params) -> dict[str, Any]:
        """A call as the user, signing in again once if the server forgot them.

        A computer that slept for hours wakes up with a ticket that expired:
        the clock this process counts with stopped meanwhile.
        """
        headers, used = self.headers(), self._ticket
        try:
            return self._exchange(method, path, params, headers)
        except ApiException as exc:
            # Nothing was done: the server refuses before it looks at the request.
            if exc.code != "pve.signed_out" or used is None:
                raise
            self._sign_in_again(used, exc)
        return self._exchange(method, path, params, self.headers())

    def _sign_in_again(self, used: str, cause: ApiException) -> None:
        with self._lock:
            if self._ticket != used:
                return  # another thread did it
            try:
                answer = self._sign_in({"username": self.username, "password": self.secret})
            except ApiException as exc:
                if exc.code == "pve.login_failed":
                    raise ApiException(409, "pve.signed_out", exc.detail) from cause
                raise
            if answer.get("NeedTFA"):
                raise cause  # only the person has the code
            self._keep(answer)

    def _call(self, method: str, path: str, params: Params, headers: dict[str, str]) -> Any:
        return self._exchange(method, path, params, headers).get("data")

    def _exchange(
        self, method: str, path: str, params: Params, headers: dict[str, str]
    ) -> dict[str, Any]:
        encoded = urlencode({k: v for k, v in params.items() if v is not None}, doseq=True)
        url = f"/api2/json{path}"
        body = None
        if method in ("POST", "PUT"):
            body = encoded
            headers = {**headers, "Content-Type": "application/x-www-form-urlencoded"}
        elif encoded:
            url += f"?{encoded}"
        conn = self._connection()
        try:
            conn.request(method, url, body, headers)
            response = conn.getresponse()
            self._heard(response)
            return self._answer(response)
        except ssl.SSLCertVerificationError as exc:
            raise ApiException(409, "pve.certificate_changed", str(exc)) from exc
        except (OSError, http.client.HTTPException) as exc:
            raise unreachable(self.host, self.port, exc) from exc
        finally:
            conn.close()

    def _heard(self, response: http.client.HTTPResponse) -> None:
        """What an answer says beside its content."""

    def screen(self, path: str) -> str:
        """The address of a console, of a VM or of a node."""
        return path

    @staticmethod
    def _answer(response: http.client.HTTPResponse) -> dict[str, Any]:
        raw = response.read(MAX_ANSWER)
        if response.getheader("Content-Encoding") == "gzip":  # the journal always is
            try:
                raw = zlib.decompressobj(zlib.MAX_WBITS | 16).decompress(raw, MAX_ANSWER)
            except zlib.error as exc:
                raise ApiException(502, "pve.bad_answer", str(exc)) from exc
        try:
            answer = json.loads(raw) if raw else {}
        except ValueError:
            answer = {}
        if response.status == 200:
            if not isinstance(answer, dict):
                raise ApiException(502, "pve.bad_answer", "unexpected answer")
            return answer
        # The reason is in the status line, the fields at fault in "errors".
        detail = response.reason or f"HTTP {response.status}"
        errors = answer.get("errors") if isinstance(answer, dict) else None
        if isinstance(errors, dict):
            detail += " " + "; ".join(f"{k}: {str(v).strip()}" for k, v in errors.items())
        if response.status == 401:
            raise ApiException(409, "pve.signed_out", detail)
        if response.status == 403:
            raise ApiException(403, "pve.forbidden", detail)
        raise ApiException(409, "pve.refused", detail)

    def upload(
        self,
        path: str,
        fields: Params,
        file: Path,
        on_sent: Callable[[int], None],
        name: str | None = None,
    ) -> Any:
        """A form with a file, streamed; on_sent hears how many bytes went, and may raise."""
        boundary = f"kvmstudio-{secrets.token_hex(16)}"
        head = "".join(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
            for k, v in fields.items()
        )
        head += (
            f'--{boundary}\r\nContent-Disposition: form-data; name="filename"; '
            f'filename="{name or file.name}"\r\nContent-Type: application/octet-stream\r\n\r\n'
        )
        tail = f"\r\n--{boundary}--\r\n"

        def body() -> Iterator[bytes]:
            yield head.encode()
            with file.open("rb") as f:
                while chunk := f.read(CHUNK):
                    yield chunk
                    on_sent(len(chunk))
            yield tail.encode()

        # The server copies the file to its storage before it answers.
        conn = self._connection(timeout=600)
        size = len(head.encode()) + file.stat().st_size + len(tail)
        try:
            self._send_form(
                conn,
                f"/api2/json{path}",
                body(),
                {
                    **self.headers(),
                    "Content-Type": f"multipart/form-data; boundary={boundary}",
                    "Content-Length": str(size),
                },
            )
            return self._answer(conn.getresponse()).get("data")
        except (OSError, http.client.HTTPException) as exc:
            raise unreachable(self.host, self.port, exc) from exc
        finally:
            conn.close()

    def _send_form(
        self,
        conn: http.client.HTTPSConnection,
        url: str,
        body: Iterator[bytes],
        headers: dict[str, str],
    ) -> None:
        try:
            conn.request("POST", url, body, headers)
        except (BrokenPipeError, ConnectionResetError, ssl.SSLEOFError):
            # The server hangs up on a form it refuses: its reason may be there to read.
            with contextlib.suppress(OSError, http.client.HTTPException):
                self._answer(conn.getresponse())
            raise

    def progress(self, upid: str) -> float | None:
        """How far a task is, from 0 to 1, when its log tells."""
        path = f"{_task_path(upid)}/log"
        lines = int(self.answer("GET", path, limit=1).get("total") or 0)
        rows = self.get(path, start=max(0, lines - _LOG_TAIL), limit=_LOG_TAIL) or []
        for row in reversed(rows):
            if told := _PERCENT_RE.findall(str(row.get("t", ""))):
                return min(1.0, float(told[-1]) / 100)
        return None

    def stop(self, upid: str) -> None:
        self.delete(_task_path(upid))

    def wait(
        self,
        upid: Any,
        tick: Callable[[], None] = lambda: None,
        silence: float = TASK_SILENCE_S,
    ) -> None:
        """Follow a task of the server to its end; tick may raise to stop waiting."""
        if not isinstance(upid, str) or not upid.startswith("UPID:"):
            return  # done at once
        path = _task_path(upid)
        since = time.monotonic()
        while True:
            try:
                status = self.get(f"{path}/status")
                since = time.monotonic()
            except ApiException as exc:
                # The server goes on without us: its task is asked for again. Overloaded, its web
                # server also refuses in the place of the service behind it ("Broken pipe").
                passing = exc.code in ("pve.unreachable", "pve.refused")
                if not passing or time.monotonic() - since > silence:
                    raise
                tick()
                time.sleep(_TASK_POLL)
                continue
            if status.get("status") == "stopped":
                result = str(status.get("exitstatus", ""))
                if result == "OK" or result.startswith("WARNINGS"):
                    return
                raise ApiException(409, "pve.task_failed", result)
            tick()
            time.sleep(_TASK_POLL)
