"""A vCenter server: the hosts it manages, each seen as the ESXi server it is.

What one host has once each is named the same way on every ESXi server (see
client.py). Here those names are turned into the objects of the chosen host on
the way out, and back on the way in, so the rest needs to know nothing of it.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import http.client
import re
import ssl
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from urllib.parse import quote, urlsplit

from ..errors import ApiException
from ..pve.client import TIMEOUT, tls_context, unreachable
from ..pve.migrate import Migration, Target
from ..pve.vms import RemoteVm, Storage
from ..services.tasks import Cancelled, Task
from . import host as hosts
from .client import DATACENTER, FOLDER, HOST, POOL, EsxiClient, Ref, el, ref, text
from .vms import vm_ref

_ROOT: Ref = ("Folder", "ha-folder-root")
# How long the list of hosts is believed.
_FRESH_S = 30.0
_VM = re.compile(r"vm-(\d{1,9})")


@dataclass(frozen=True, slots=True)
class Place:
    """A host, with where its VMs are made."""

    name: str
    host: Ref
    pool: Ref
    datacenter: Ref
    # Of the datacenter, with the folders it is in.
    path: str
    folder: Ref


class _Shared:
    """What every view of the same connection has in common."""

    def __init__(self) -> None:
        self.cookie = ""
        self.content: dict[str, Ref] = {}
        self.places: list[Place] = []
        self.read = 0.0
        self.lock = threading.Lock()
        # Address of a host -> what its certificate is, as this server tells it.
        self.trusted: dict[str, str] = {}


class VcenterClient(EsxiClient):
    """One signed in user. on(name) is the same connection, turned to one host."""

    vcenter = True

    def __init__(
        self, host: str, port: int, username: str, secret: str, certificate: str | None
    ) -> None:
        self._shared = _Shared()
        self._place: Place | None = None
        super().__init__(host, port, username, secret, certificate)

    @property
    def _cookie(self) -> str:
        return self._shared.cookie

    @_cookie.setter
    def _cookie(self, value: str) -> None:
        self._shared.cookie = value

    def login(self, otp: str | None = None) -> None:
        about = super().call("RetrieveServiceContent", ("ServiceInstance", "ServiceInstance"))
        content = about.find("returnval")
        self._shared.content = {
            row.tag: (row.get("type", ""), row.text or "")
            for row in (content if content is not None else ())
            if row.get("type")
        }
        self._sign_in()

    # Names

    @property
    def node(self) -> str:
        return self._place.name if self._place else self.host

    def beside(self) -> tuple[ET.Element, ...]:
        return (ref("pool", POOL), ref("host", HOST))

    def places(self) -> list[EsxiClient]:
        return [self._turned_to(place) for place in self._hosts()]

    def on(self, node: str) -> EsxiClient:
        for place in self._hosts():
            if place.name == node:
                return self._turned_to(place)
        raise ApiException(404, "esxi.no_host", node)

    def _turned_to(self, place: Place) -> VcenterClient:
        view = copy.copy(self)
        view._place = place
        return view

    def _there(self) -> Place:
        if self._place is None:
            found = self._hosts()
            if not found:
                raise ApiException(404, "esxi.no_host", self.host)
            self._place = found[0]
        return self._place

    def _named(self, target: Ref) -> Ref:
        kind, name = target
        if kind == "VirtualMachine":
            return (kind, f"vm-{name}") if name.isdigit() else target
        if target == _ROOT:
            return self._shared.content["rootFolder"]
        if target in (HOST, FOLDER, POOL) or name == DATACENTER:
            place = self._there()
            return {
                HOST: place.host,
                FOLDER: place.folder,
                POOL: place.pool,
            }.get(target, place.datacenter)
        if target == hosts.NETWORKS:
            own = super().call(
                "RetrievePropertiesEx",
                self._shared.content["propertyCollector"],
                _asked(self._there().host, "configManager.networkSystem"),
                el("options"),
            )
            return kind, text(own, "returnval/objects/propSet/val")
        if name.startswith("ha-"):  # one of its managers
            known = self._shared.content.get(kind[0].lower() + kind[1:])
            if known is None:
                raise ApiException(409, "esxi.not_on_vcenter", kind)
            return known
        return target

    def _send(
        self,
        method: str,
        target: Ref,
        args: tuple[ET.Element | None, ...],
        timeout: float = TIMEOUT,
    ) -> ET.Element:
        turned = copy.deepcopy(args)
        for arg in turned:
            for node in arg.iter() if arg is not None else ():
                if kind := node.get("type"):
                    node.text = self._named((kind, node.text or ""))[1]
        answer = super()._send(method, self._named(target), turned, timeout)
        root = self._shared.content.get("rootFolder")
        for node in answer.iter():
            if kind := node.get("type"):
                name = node.text or ""
                if kind == "VirtualMachine" and (found := _VM.fullmatch(name)):
                    node.text = found[1]
                elif (kind, name) == root:
                    node.text = _ROOT[1]
        return answer

    def _answers(self) -> bool:
        return bool(self.get(_ROOT, "name"))

    # The hosts

    def _hosts(self) -> list[Place]:
        with self._shared.lock:
            if self._shared.read and time.monotonic() - self._shared.read < _FRESH_S:
                return self._shared.places
            self._shared.places = self._read_hosts()
            self._shared.read = time.monotonic()
            return self._shared.places

    def _read_hosts(self) -> list[Place]:
        made = self.call(
            "CreateContainerView",
            self._shared.content["viewManager"],
            ref("container", _ROOT),
            el("type", "HostSystem"),
            el("recursive", True),
        )
        view: Ref = ("ContainerView", text(made, "returnval"))
        try:
            rows = self.read(
                view, "name", "parent", "runtime.connectionState", through="view", of="HostSystem"
            )
        finally:
            with contextlib.suppress(ApiException):
                self.call("DestroyView", view)
        found = []
        for key, props in rows.items():
            parent = props.get("parent")
            if parent is None or text(props.get("runtime.connectionState"), ".") != "connected":
                continue
            compute: Ref = (parent.get("type", ""), parent.text or "")
            pool = self.value(compute, "resourcePool")
            datacenter, path = self._datacenter(compute)
            folder = self.value(datacenter, "vmFolder")
            found.append(
                Place(
                    text(props.get("name"), "."),
                    ("HostSystem", key),
                    ("ResourcePool", pool.text or ""),
                    datacenter,
                    path,
                    ("Folder", folder.text or ""),
                )
            )
        return sorted(found, key=lambda p: (p.name.lower(), p.name))

    def _datacenter(self, at: Ref) -> tuple[Ref, str]:
        found: Ref | None = None
        names: list[str] = []
        while True:
            props = self.get(at, "name", "parent")
            parent = props.get("parent")
            if at[0] == "Datacenter":
                found = at
            if found is not None and parent is not None:
                names.insert(0, text(props.get("name"), "."))
            if parent is None:
                if found is None:
                    raise ApiException(502, "pve.bad_answer", "a host out of any datacenter")
                return found, "/".join(names)
            at = parent.get("type", ""), parent.text or ""

    # Files: the disks of an export and the screens come from the host itself.

    def trust(self, address: str, thumbprint: str) -> None:
        self._shared.trusted[address] = thumbprint.replace(":", "").lower()

    def _way(self, where: str, timeout: float) -> tuple[http.client.HTTPSConnection, str]:
        if where.startswith("https://"):
            parts = urlsplit(where)
            host, port = parts.hostname or "", parts.port or 443
            path = parts.path + (f"?{parts.query}" if parts.query else "")
            context = self.tls_of(host, port)
            conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=context)
            return conn, path
        return super()._way(
            where.replace(f"dcPath={DATACENTER}", f"dcPath={quote(self._there().path, safe='')}"),
            timeout,
        )

    def tls_of(self, host: str, port: int) -> ssl.SSLContext:
        """Only the certificate this server, itself trusted, says the host has."""
        if (host, port) == (self.host, self.port):
            return self.tls
        told = self._shared.trusted.get(f"{host}:{port}", "")
        try:
            shown = ssl.get_server_certificate((host, port), timeout=10)
        except OSError as exc:
            raise unreachable(host, port, exc) from exc
        raw = ssl.PEM_cert_to_DER_cert(shown)
        digests = {
            hashlib.sha1(raw, usedforsecurity=False).hexdigest(),
            hashlib.sha256(raw).hexdigest(),
        }
        if told not in digests:
            raise ApiException(409, "pve.certificate_changed", f"{host}:{port}")
        return tls_context(shown)


def _asked(target: Ref, path: str) -> ET.Element:
    return el(
        "specSet",
        el("propSet", el("type", target[0]), el("pathSet", path)),
        el("objectSet", ref("obj", target)),
    )


# From a host to another


def _vcenter(client: EsxiClient) -> VcenterClient:
    if not isinstance(client, VcenterClient):
        raise ApiException(409, "esxi.not_on_vcenter", client.host)
    return client


def plan(client: EsxiClient, vm: RemoteVm) -> Migration:
    """The other hosts, with their datastores, and those of the VM they do not reach."""
    used = {
        text(row, "name")
        for row in _vcenter(client).value(vm_ref(vm), "config.datastoreUrl").iter()
        if row.find("name") is not None
    }
    targets = []
    for place in client.places():
        if place.node == vm.node:
            continue
        there = [
            Storage(s.name, s.content, s.total - s.used, s.total) for s in hosts.datastores(place)
        ]
        missing = sorted(used - {s.name for s in there})
        targets.append(Target(place.node, there, missing))
    away = any(t.missing for t in targets)
    size = client.get(vm_ref(vm), "summary.storage").get("summary.storage")
    return Migration(targets, int(text(size, "committed") or 0) if away else 0, [])


def move(client: EsxiClient, vm: RemoteVm, node: str, storage: str | None, task: Task) -> None:
    """To another host, running or not; storage: where its disks go there."""
    if vm.node == node:
        raise ApiException(409, "pve.same_node", f"{vm.name} is already on {node}")
    there = _vcenter(_vcenter(client).on(node))
    place = there._there()
    datastore = next((k for k, s in hosts.datastore_refs(there) if s.name == storage), None)
    if storage and datastore is None:
        raise ApiException(404, "esxi.no_datastore", f"no datastore {storage}")
    spec = el(
        "spec",
        ref("datastore", datastore) if datastore else None,
        ref("pool", place.pool),
        ref("host", place.host),
    )
    running: list[Ref] = []

    def on_progress(made: Ref, part: float) -> None:
        running[:] = [made]
        task.report(part, vm.name)

    try:
        client.run("RelocateVM_Task", vm_ref(vm), spec, on_progress=on_progress)
    except Cancelled:
        if running:
            with contextlib.suppress(ApiException):
                client.call("CancelTask", running[0])
        raise
