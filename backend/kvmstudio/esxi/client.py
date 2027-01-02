"""The web services API of an ESXi server: XML over HTTPS.

As for the other servers, nothing is sent before its certificate is accepted.
"""

from __future__ import annotations

import contextlib
import http.client
import ssl
import threading
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from ..errors import ApiException
from ..pve.client import (
    CHUNK,
    MAX_ANSWER,
    TASK_SILENCE_S,
    TIMEOUT,
    tls_context,
    unreachable,
)

DEFAULT_PORT = 443
# The objects an ESXi server has once each, always under these names.
HOST = ("HostSystem", "ha-host")
FOLDER = ("Folder", "ha-folder-vm")
POOL = ("ResourcePool", "ha-root-pool")
DATACENTER = "ha-datacenter"
_TASK_POLL = 0.5
# A file on its way: without a byte for this long, the connection is broken.
SILENCE_S = 60.0
_ENVELOPE = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<e:Envelope xmlns:e="http://schemas.xmlsoap.org/soap/envelope/" '
    'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><e:Body>%s</e:Body></e:Envelope>'
)
_CODES = {
    "InvalidLogin": (403, "pve.login_failed"),
    "NotAuthenticated": (409, "pve.signed_out"),
    "ConcurrentAccess": (409, "esxi.changed"),
    "NoPermission": (403, "pve.forbidden"),
    # What a free licence answers to every change.
    "RestrictedVersion": (409, "esxi.licence"),
}

# Kind and name of an object of the server.
Ref = tuple[str, str]


class Fault(ApiException):
    """What the server refused, with the name it gives to the reason."""

    def __init__(self, status: int, code: str, detail: str, name: str) -> None:
        super().__init__(status, code, detail)
        self.name = name


def el(name: str, *content: Any, kind: str | None = None) -> ET.Element:
    """<name xsi:type="kind">content</name>; what is None is left out."""
    node = ET.Element(name, {"xsi:type": kind} if kind else {})
    for part in content:
        if isinstance(part, ET.Element):
            node.append(part)
        elif isinstance(part, bool):
            node.text = str(part).lower()
        elif part is not None:
            node.text = str(part)
    return node


def ref(name: str, target: Ref) -> ET.Element:
    node = el(name, target[1])
    node.set("type", target[0])
    return node


def text(node: ET.Element | None, path: str, default: str = "") -> str:
    found = node.find(path) if node is not None else None
    return (found.text or "") if found is not None else default


def number(node: ET.Element | None, path: str) -> int:
    return int(text(node, path) or 0)


def kind_of(node: ET.Element) -> str:
    return node.get("xsi:type", "")


def _parse(raw: bytes) -> ET.Element:
    """The answer without its namespaces: they say nothing here."""
    if b"<!DOCTYPE" in raw:  # never there: no entity is ever expanded
        raise ApiException(502, "pve.bad_answer", "unexpected document type")
    try:
        root = ET.fromstring(raw)  # noqa: S314
    except ET.ParseError as exc:
        raise ApiException(502, "pve.bad_answer", str(exc)) from exc
    for node in root.iter():
        node.tag = node.tag.rpartition("}")[2]
        for key in [k for k in node.attrib if k.endswith("}type")]:
            node.set("xsi:type", node.attrib.pop(key).rpartition(":")[2])
    return root


def file_path(datastore: str, path: str) -> str:
    """Where a file of a datastore is read and written."""
    return f"/folder/{quote(path)}?{urlencode({'dcPath': DATACENTER, 'dsName': datastore})}"


class EsxiClient:
    """One signed in user of one server. Every call opens its own connection."""

    # Whether it manages several hosts (see vcenter.py).
    vcenter = False

    def __init__(
        self, host: str, port: int, username: str, secret: str, certificate: str | None
    ) -> None:
        self.host, self.port, self.username = host, port, username
        # In memory only: signs in again when the server ends the session.
        self.secret = secret
        self.tls = tls_context(certificate)
        self._cookie = ""
        self._lock = threading.Lock()

    def login(self, otp: str | None = None) -> None:
        if self.api_type() != "HostAgent":
            raise ApiException(422, "esxi.not_a_host", "This server is not an ESXi host")
        self._sign_in()

    def api_type(self) -> str:
        """HostAgent for a host, VirtualCenter for what manages several."""
        about = self.call("RetrieveServiceContent", ("ServiceInstance", "ServiceInstance"))
        return text(about, "returnval/about/apiType")

    @property
    def node(self) -> str:
        """The name of the host."""
        return self.host

    def beside(self) -> tuple[ET.Element, ...]:
        """Where a new VM is made: its pool, and its host when there are several."""
        return (ref("pool", POOL),)

    def places(self) -> list[EsxiClient]:
        """Each host it manages: itself."""
        return [self]

    def on(self, node: str) -> EsxiClient:
        """The one of these names."""
        del node
        return self

    def trust(self, address: str, thumbprint: str) -> None:
        """What the certificate of another address is: a host only knows itself."""

    def tls_of(self, host: str, port: int) -> ssl.SSLContext:
        del host, port
        return self.tls

    def _sign_in(self) -> None:
        self._send(
            "Login",
            ("SessionManager", "ha-sessionmgr"),
            (el("userName", self.username), el("password", self.secret)),
        )

    def headers(self) -> dict[str, str]:
        return {"Cookie": self._cookie}

    def _connection(self, timeout: float = TIMEOUT) -> http.client.HTTPSConnection:
        return http.client.HTTPSConnection(self.host, self.port, timeout=timeout, context=self.tls)

    def call(
        self, method: str, target: Ref, *args: ET.Element | None, timeout: float = TIMEOUT
    ) -> ET.Element:
        """The answer of a method of an object of the server."""
        cookie = self._cookie
        try:
            return self._send(method, target, args, timeout)
        except ApiException as exc:
            if exc.code != "pve.signed_out" or not cookie:
                raise
        self._renew(cookie)
        return self._send(method, target, args, timeout)

    def _renew(self, cookie: str) -> None:
        with self._lock:
            if self._cookie == cookie:  # else another call signed in meanwhile
                self._sign_in()

    def _send(
        self,
        method: str,
        target: Ref,
        args: tuple[ET.Element | None, ...],
        timeout: float = TIMEOUT,
    ) -> ET.Element:
        body = el(method, ref("_this", target), *args)
        body.set("xmlns", "urn:vim25")
        headers = {"Content-Type": "text/xml; charset=utf-8", "SOAPAction": "urn:vim25/7.0"}
        if self._cookie:
            headers.update(self.headers())
        conn = self._connection(timeout)
        try:
            conn.request(
                "POST",
                "/sdk",
                (_ENVELOPE % ET.tostring(body, encoding="unicode")).encode(),
                headers,
            )
            response = conn.getresponse()
            raw = response.read(MAX_ANSWER)
            if cookie := response.getheader("Set-Cookie"):
                self._cookie = cookie.partition(";")[0]
        except ssl.SSLCertVerificationError as exc:
            raise ApiException(409, "pve.certificate_changed", str(exc)) from exc
        except (OSError, http.client.HTTPException) as exc:
            raise unreachable(self.host, self.port, exc) from exc
        finally:
            conn.close()
        if response.status not in (200, 500):  # 500 carries the reason
            raise ApiException(502, "pve.bad_answer", f"HTTP {response.status} {response.reason}")
        answer = _parse(raw)
        fault = answer.find("Body/Fault")
        if fault is not None:
            detail = fault.find("detail/*")
            name = kind_of(detail) or detail.tag.removesuffix("Fault") if detail is not None else ""
            status, code = _CODES.get(name, (409, "pve.refused"))
            raise Fault(status, code, text(fault, "faultstring").strip() or name, name)
        found = answer.find("Body/*")
        if found is None:
            raise ApiException(502, "pve.bad_answer", "empty answer")
        return found

    # Reading

    def read(
        self, target: Ref, *paths: str, through: str | None = None, of: str = ""
    ) -> dict[str, dict[str, ET.Element]]:
        """Properties of an object; or, through one of its properties, of the
        objects of type `of` listed there. By object, then by property."""
        chosen = el(
            "objectSet",
            ref("obj", target),
            el("skip", through is not None),
            el(
                "selectSet",
                el("type", target[0]),
                el("path", through),
                el("skip", False),
                kind="TraversalSpec",
            )
            if through
            else None,
        )
        wanted = el("propSet", el("type", of or target[0]), *(el("pathSet", p) for p in paths))
        collector = ("PropertyCollector", "ha-property-collector")
        args = (el("specSet", wanted, chosen), el("options"))
        cookie = self._cookie
        answer = self.call("RetrievePropertiesEx", collector, *args)
        # Once the session has ended, the server answers with nothing instead of
        # an error. The host itself always has a name.
        itself = paths == ("name",) and through is None
        # A vCenter server names it beside what it kept back.
        ended = any(
            kind_of(fault) == "NotAuthenticated"
            for fault in answer.iterfind("returnval/objects/missingSet/fault/fault")
        )
        if ended or (answer.find("returnval") is None and not itself and not self._answers()):
            self._renew(cookie)
            answer = self.call("RetrievePropertiesEx", collector, *args)
        found: dict[str, dict[str, ET.Element]] = {}
        while True:
            for row in answer.iterfind("returnval/objects"):
                found[text(row, "obj")] = {
                    text(prop, "name"): value
                    for prop in row.iterfind("propSet")
                    if (value := prop.find("val")) is not None
                }
            token = text(answer, "returnval/token")
            if not token:
                return found
            answer = self.call("ContinueRetrievePropertiesEx", collector, el("token", token))

    def _answers(self) -> bool:
        return bool(self.get(HOST, "name"))

    def get(self, target: Ref, *paths: str) -> dict[str, ET.Element]:
        """The properties of one object; one it does not have is absent."""
        return next(iter(self.read(target, *paths).values()), {})

    def value(self, target: Ref, path: str) -> ET.Element:
        """A property the server always has; missing, the account may not read it."""
        found = self.get(target, path).get(path)
        if found is None:
            raise ApiException(403, "pve.forbidden", path)
        return found

    # Long operations

    def run(
        self,
        method: str,
        target: Ref,
        *args: ET.Element | None,
        tick: Callable[[], None] = lambda: None,
        on_progress: Callable[[Ref, float], None] | None = None,
        silence: float = TASK_SILENCE_S,
    ) -> ET.Element | None:
        """A method that starts a task, followed to its end; what it made.

        on_progress hears of the task and how far it is; as tick, it may raise.
        """
        task = ("Task", text(self.call(method, target, *args), "returnval"))
        since = time.monotonic()
        part = 0.0
        while True:
            try:
                info = self.value(task, "info")
                since = time.monotonic()
            except ApiException as exc:
                # The server goes on without us: its task is asked for again.
                if exc.code != "pve.unreachable" or time.monotonic() - since > silence:
                    raise
                if on_progress is not None:
                    on_progress(task, part)
                tick()
                time.sleep(_TASK_POLL)
                continue
            state = text(info, "state")
            if state == "success":
                return info.find("result")
            if state == "error":
                error = info.find("error")
                fault = error.find("fault") if error is not None else None
                name = kind_of(fault) if fault is not None else ""
                status, code = _CODES.get(name, (409, "pve.task_failed"))
                raise ApiException(status, code, text(error, "localizedMessage") or name)
            part = number(info, "progress") / 100
            if on_progress is not None:
                on_progress(task, part)
            tick()
            time.sleep(_TASK_POLL)

    # Files of the datastores

    def put(self, datastore: str, path: str, file: Path, on_sent: Callable[[int], None]) -> None:
        """Send a file, streamed; on_sent hears how many bytes went, and may raise."""

        def body() -> Iterator[bytes]:
            with file.open("rb") as f:
                while chunk := f.read(CHUNK):
                    yield chunk
                    on_sent(len(chunk))

        length = {
            "Content-Length": str(file.stat().st_size),
            "Content-Type": "application/octet-stream",
        }
        with self._answer("PUT", file_path(datastore, path), body(), length) as response:
            response.read(MAX_ANSWER)

    def send(self, where: str, blocks: Iterator[bytes], size: int) -> None:
        """That many bytes, to an address the server gave."""
        length = {"Content-Length": str(size), "Content-Type": "application/octet-stream"}
        with self._answer("PUT", where, blocks, length) as response:
            response.read(MAX_ANSWER)

    def fetch(self, where: str, start: int = 0) -> Iterator[bytes]:
        """What the server has at this path, from this byte on, part by part."""
        asked = {"Range": f"bytes={start}-"} if start else {}
        with self._answer("GET", where, None, asked) as response:
            if start and response.status != 206:
                raise ApiException(502, "pve.bad_answer", "the server sent it from the start")
            while chunk := response.read(CHUNK):
                yield chunk
            if response.length:  # cut, which http.client says nothing of
                raise http.client.IncompleteRead(b"", response.length)

    def _way(self, where: str, timeout: float) -> tuple[http.client.HTTPSConnection, str]:
        """The connection to ask on, and the path to ask for."""
        return self._connection(timeout), where

    @contextlib.contextmanager
    def _answer(
        self,
        method: str,
        where: str,
        body: Iterator[bytes] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Iterator[http.client.HTTPResponse]:
        conn, where = self._way(where, SILENCE_S)
        try:
            conn.request(method, where, body, {**self.headers(), **(headers or {})})
            response = conn.getresponse()
            if response.status not in (200, 201, 206):
                said = " ".join(response.read(2000).decode(errors="replace").split())
                reason = f"HTTP {response.status} {said or response.reason}"
                raise ApiException(409, "pve.refused", reason)
            yield response
        except (OSError, http.client.HTTPException) as exc:
            raise unreachable(self.host, self.port, exc) from exc
        finally:
            conn.close()
