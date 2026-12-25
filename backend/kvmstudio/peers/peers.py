"""The other KVM Studio the user connected to, and the sessions open now.

A peer is a colleague's KVM Studio with LAN sharing on: we sign in there with
one of its accounts, as a browser would, and it applies the rights of that account
to everything we ask. peers.json keeps where it is and which certificate was
accepted; the password stays in memory until the connection is closed.
"""

from __future__ import annotations

import contextlib
import http.client
import json
import secrets
import threading
from collections.abc import Iterator
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from ..config import config_dir
from ..errors import ApiException
from ..private_files import write_private
from ..pve.client import check_certificate, fingerprint, tls_context, unreachable
from ..pve.servers import check_host

DEFAULT_PORT = 60443
# Cloning or powering off may take the peer a while to answer.
TIMEOUT = 60.0
MAX_ANSWER = 16 * 1024 * 1024
JSON = "application/json"


class Peer(BaseModel):
    id: str
    host: str
    port: int = Field(default=DEFAULT_PORT, ge=1, le=65535)
    # PEM of the certificate the user accepted; None: signed by a known authority.
    certificate: str | None = None
    # The account used there; empty: "guest", the only one before 1.2.2.
    user: str = ""
    # Its password is in the keyring of the system.
    saved: bool = False
    # How the person calls it; empty: by its address.
    name: str = ""


_LIST = TypeAdapter(list[Peer])


def peers_path() -> Path:
    return config_dir() / "peers.json"


class PeerClient:
    """One session on one peer. Every call opens its own connection."""

    def __init__(
        self, host: str, port: int, user: str, password: str, certificate: str | None
    ) -> None:
        self.host, self.port = host, port
        self._user, self._password = user, password
        self.tls = tls_context(certificate)
        self._cookie = ""
        self._lock = threading.Lock()

    @property
    def address(self) -> str:
        return f"[{self.host}]:{self.port}" if ":" in self.host else f"{self.host}:{self.port}"

    @property
    def cookie(self) -> str:
        return self._cookie

    def login(self) -> None:
        body = json.dumps(
            {"password": self._password, **({"user": self._user} if self._user else {})}
        ).encode()
        status, answer, cookies = self._send("POST", "/api/auth/login", body)
        if status == 401:
            raise ApiException(403, "peer.login_failed", "Wrong name or password")
        if status == 429:
            raise ApiException(429, "peer.locked", _detail(answer))
        jar = SimpleCookie()
        for line in cookies:
            try:
                jar.load(line)
            except CookieError:
                continue
        if status != 204 or not jar:
            raise ApiException(502, "peer.not_kvm_studio", f"{self.address}: HTTP {status}")
        self._cookie = "; ".join(f"{k}={m.value}" for k, m in jar.items())

    def request(
        self, method: str, path: str, body: bytes | None = None, *, kind: str = JSON
    ) -> tuple[int, bytes]:
        """Status and JSON of the answer; signs in again once when the session is over."""
        used = self._cookie
        status, answer, _ = self._send(method, path, body, kind)
        if status != 401:
            return status, answer
        self._login_again(used)
        status, answer, _ = self._send(method, path, body, kind)
        return status, answer

    def _login_again(self, used: str) -> None:
        with self._lock:
            if self._cookie == used:
                self.login()

    @contextlib.contextmanager
    def stream(self, method: str, path: str) -> Iterator[http.client.HTTPResponse]:
        """A long answer, read as it comes; what it says is only checked by its status."""
        for attempt in range(2):
            used = self._cookie
            conn = http.client.HTTPSConnection(
                self.host, self.port, timeout=TIMEOUT, context=self.tls
            )
            try:
                try:
                    conn.request(method, path, headers={"Cookie": used})
                    response = conn.getresponse()
                except (OSError, http.client.HTTPException) as exc:
                    raise unreachable(self.host, self.port, exc) from exc
                if response.status == 401 and not attempt:
                    self._login_again(used)
                    continue
                if response.status >= 300:
                    answer = response.read(MAX_ANSWER)
                    raise ApiException(409, _code(answer) or "peer.not_kvm_studio", _detail(answer))
                yield response
                return
            finally:
                conn.close()

    def get(self, path: str) -> Any:
        status, answer = self.request("GET", path)
        try:
            data = json.loads(answer)
        except ValueError as exc:
            raise ApiException(502, "peer.not_kvm_studio", f"{self.address}: {exc}") from exc
        if status != 200:
            raise ApiException(502, "peer.not_kvm_studio", f"{self.address}: HTTP {status}")
        return data

    def _send(
        self, method: str, path: str, body: bytes | None, kind: str = JSON
    ) -> tuple[int, bytes, list[str]]:
        headers = {"Content-Type": kind} if body else {}
        if self._cookie:
            headers["Cookie"] = self._cookie
        conn = http.client.HTTPSConnection(self.host, self.port, timeout=TIMEOUT, context=self.tls)
        try:
            conn.request(method, path, body, headers)
            response = conn.getresponse()
            answer = response.read(MAX_ANSWER + 1)
            if len(answer) > MAX_ANSWER:
                raise ApiException(502, "peer.not_kvm_studio", "answer too large")
            return response.status, answer, response.headers.get_all("Set-Cookie") or []
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise unreachable(self.host, self.port, exc) from exc
        finally:
            conn.close()


def _code(answer: bytes) -> str:
    try:
        return str(json.loads(answer)["error"]["code"])
    except (ValueError, KeyError, TypeError):
        return ""


def _detail(answer: bytes) -> str:
    try:
        return str(json.loads(answer)["error"]["detail"])
    except (ValueError, KeyError, TypeError):
        return ""


class Peers:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, PeerClient] = {}

    def all(self) -> list[Peer]:
        try:
            return _LIST.validate_json(peers_path().read_bytes())
        except FileNotFoundError:
            return []
        except (OSError, ValidationError) as exc:
            raise ApiException(500, "pve.servers_file", f"{peers_path()}: {exc}") from exc

    def _save(self, peers: list[Peer]) -> None:
        write_private(peers_path(), _LIST.dump_json(peers, indent=2) + b"\n")

    def known(self, host: str, port: int) -> Peer | None:
        key = check_host(host), port
        return next((p for p in self.all() if (p.host, p.port) == key), None)

    def connected(self, peer_id: str) -> bool:
        return peer_id in self._sessions

    def client(self, peer_id: str) -> PeerClient:
        client = self._sessions.get(peer_id)
        if client is None:
            if all(p.id != peer_id for p in self.all()):
                raise ApiException(404, "peer.unknown", f"no peer {peer_id}")
            raise ApiException(409, "peer.signed_out", "Not connected to this KVM Studio")
        return client

    def connect(
        self,
        host: str,
        port: int,
        password: str,
        accepted: str | None = None,
        *,
        user: str = "",
    ) -> Peer:
        """Sign in and remember the peer; accepted: the fingerprint the user agreed to.

        Nothing is sent before its certificate is accepted.
        """
        host = check_host(host)
        known = self.known(host, port)
        certificate = known.certificate if known else None
        shown = check_certificate(host, port, certificate)
        if shown is not None:
            print_ = fingerprint(shown)
            if accepted != print_:
                changed = certificate is not None
                code = "pve.certificate_changed" if changed else "pve.unknown_certificate"
                raise ApiException(409, code, print_)
            certificate = shown
        client = PeerClient(host, port, user, password, certificate)
        client.login()
        client.get("/api/info")
        with self._lock:
            peer = Peer(
                id=known.id if known else secrets.token_hex(6),
                host=host,
                port=port,
                certificate=certificate,
                user=user,
                saved=known.saved if known else False,
                name=known.name if known else "",
            )
            # In its place: signing in again does not move it in the list.
            peers = self.all()
            at = next((i for i, p in enumerate(peers) if p.id == peer.id), len(peers))
            peers[at : at + 1] = [peer]
            self._save(peers)
            self._sessions[peer.id] = client
        return peer

    def _update(self, id_: str, **values: object) -> None:
        with self._lock:
            self._save([p.model_copy(update=values) if p.id == id_ else p for p in self.all()])

    def mark_saved(self, id_: str, saved: bool) -> None:
        self._update(id_, saved=saved)

    def rename(self, id_: str, name: str) -> None:
        if all(p.id != id_ for p in self.all()):
            raise ApiException(404, "peer.unknown", f"no peer {id_}")
        self._update(id_, name=name)

    def disconnect(self, peer_id: str) -> None:
        with self._lock:
            client = self._sessions.pop(peer_id, None)
        if client is not None:
            with contextlib.suppress(ApiException):  # its session ends by itself
                client.request("POST", "/api/auth/logout")

    def forget(self, peer_id: str) -> None:
        self.disconnect(peer_id)
        with self._lock:
            self._save([p for p in self.all() if p.id != peer_id])
