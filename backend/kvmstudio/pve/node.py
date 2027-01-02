"""A node of a Proxmox VE server itself: how busy it is, its storages, its
images, its networks, its latest tasks and its power."""

from __future__ import annotations

import contextlib
import ipaddress
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, urlsplit

from ..errors import ApiException
from ..services.tasks import Cancelled, Task
from . import vms as remote
from .client import PveClient
from .upload import Content, check_room, stored_name

NodePower = Literal["reboot", "shutdown"]
# What a storage takes from a file, by the end of its name.
FILE_CONTENT: dict[Content, tuple[str, ...]] = {
    "iso": (".iso", ".img"),
    "import": (".ova", ".qcow2", ".raw", ".vmdk"),
    "vztmpl": (".tar.gz", ".tar.xz", ".tar.zst"),
}
# Names of interfaces ifupdown2 takes; vmbrN is what Proxmox VE itself proposes.
_IFACE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{1,14}$")
_PORTS_RE = re.compile(r"^[A-Za-z0-9_.\-]+( [A-Za-z0-9_.\-]+)*$")
_FILE_RE = re.compile(r"^[A-Za-z0-9_][-A-Za-z0-9_.]{0,250}\.(iso|img)$", re.IGNORECASE)
# What the editor changes; the rest is shown and left to the web interface.
EDITABLE = ("bridge",)
LATEST_TASKS = 50
# Tasks that last as long as someone looks: they have no progress.
_SCREENS = ("vncproxy", "vncshell", "termproxy", "spiceproxy", "spiceshell")
LATEST_LINES = 300


@dataclass(frozen=True, slots=True)
class StorageUse:
    name: str
    type: str
    content: list[str]
    used: int
    total: int
    shared: bool


@dataclass(frozen=True, slots=True)
class NodeUse:
    """What the page of a server shows; sizes in bytes."""

    version: str
    cpu_model: str
    cpus: int
    # None when the server does not tell; cpus are its threads.
    cpu_cores: int | None
    cpu_percent: float
    memory_used: int
    memory_total: int
    disk_used: int
    disk_total: int
    uptime: int
    storages: list[StorageUse]


@dataclass(frozen=True, slots=True)
class Image:
    volume: str
    name: str
    storage: str
    size: int
    # "iso", "import" (disk images), "vztmpl" (container templates), "file".
    content: str = "iso"


@dataclass(frozen=True, slots=True)
class Volume:
    """What takes room on a storage: a disk of a VM, a backup, an image..."""

    volume: str
    name: str
    # None: it belongs to no VM.
    vmid: int | None
    content: str
    format: str
    size: int
    # What it takes for now, when the storage tells: files do, thin pools do not.
    used: int | None


@dataclass(frozen=True, slots=True)
class RemoteNetwork:
    name: str
    kind: str
    active: bool
    autostart: bool
    cidr: str
    gateway: str
    ports: str
    vlan_aware: bool
    comment: str
    editable: bool


@dataclass(frozen=True, slots=True)
class NetworkChange:
    ports: str = ""
    cidr: str = ""
    gateway: str = ""
    vlan_aware: bool = False
    autostart: bool = True
    comment: str = ""


@dataclass(frozen=True, slots=True)
class LogRow:
    """What happened on a server; a line of a system journal has only its text."""

    time: int | None
    user: str
    target: str
    text: str


@dataclass(frozen=True, slots=True)
class TaskRow:
    id: str
    kind: str
    target: str
    user: str
    started: int
    ended: int | None
    status: str
    # From 0 to 1 while it runs, when the server tells.
    progress: float | None = None


def _base(node: str) -> str:
    return f"/nodes/{remote.check_id(node)}"


def usage(client: PveClient, node: str) -> NodeUse:
    status = client.get(f"{_base(node)}/status")
    memory, disk = status["memory"], status["rootfs"]
    version = str(status.get("pveversion", "")).split("/")  # pve-manager/9.1.2/abcdef
    return NodeUse(
        version=version[1] if len(version) > 1 else "",
        cpu_model=str(status["cpuinfo"].get("model", "")),
        cpus=int(status["cpuinfo"]["cpus"]),
        cpu_cores=int(status["cpuinfo"].get("cores") or 0) or None,
        cpu_percent=100 * float(status.get("cpu") or 0),
        memory_used=int(memory["used"]),
        memory_total=int(memory["total"]),
        disk_used=int(disk["used"]),
        disk_total=int(disk["total"]),
        uptime=int(status.get("uptime") or 0),
        storages=[
            StorageUse(
                name=str(s["storage"]),
                type=str(s.get("type", "")),
                content=sorted(str(s.get("content", "")).split(",")),
                used=int(s.get("used") or 0),
                total=int(s.get("total") or 0),
                shared=bool(s.get("shared")),
            )
            for s in remote.storage_rows(client, node)
        ],
    )


def volumes(client: PveClient, node: str, storage: str) -> list[Volume]:
    """Everything on a storage, the largest first."""
    rows = client.get(f"{_base(node)}/storage/{remote.check_id(storage)}/content") or []
    found = [
        Volume(
            volume=str(row["volid"]),
            name=str(row["volid"]).partition(":")[2].rpartition("/")[2],
            vmid=int(row["vmid"]) if row.get("vmid") else None,
            content=str(row.get("content", "")),
            format=str(row.get("format", "")),
            size=int(row.get("size") or 0),
            used=int(row["used"]) if row.get("used") else None,
        )
        for row in rows
    ]
    return sorted(found, key=lambda v: (-v.size, v.volume))


# Images


def files(client: PveClient, node: str) -> list[Image]:
    found: list[Image] = []
    for storage in remote.storages(client, node):
        for content in FILE_CONTENT:
            if content in storage.content:
                found += _files(client, node, storage.name, content)
    return sorted(found, key=lambda i: (i.name.lower(), i.volume))


def _files(client: PveClient, node: str, storage: str, content: Content) -> list[Image]:
    rows = client.get(f"{_base(node)}/storage/{storage}/content", content=content) or []
    return [
        Image(str(r["volid"]), str(r["volid"]).rpartition("/")[2], storage,
              int(r.get("size") or 0), content)
        for r in rows
    ]  # fmt: skip


def content_of(name: str) -> Content | None:
    return next((c for c, ends in FILE_CONTENT.items() if name.lower().endswith(ends)), None)


# Gives what sends a file of this kind, once the person accepted the key it may need.
# Then whether it goes straight to its storage.
Deliver = Callable[
    [Content], tuple[Callable[[Task, str, Path, Callable[[float], None]], str], bool]
]


def prepare_file(
    client: PveClient, node: str, storage: str, file: Path, deliver: Deliver
) -> Callable[[Task], dict[str, Any]]:
    """Check a file of this computer now; the returned job sends it."""
    remote.check_id(node)
    remote.check_id(storage)
    content = content_of(file.name)
    if content is None or not file.is_file():
        raise ApiException(422, "pve.bad_file", str(file))
    into = next((s for s in remote.storages(client, node) if s.name == storage), None)
    if into is not None and content not in into.content:
        raise ApiException(409, "pve.storage_refuses", storage)
    # Sent under a name it has, a file would replace the other, in use or not.
    name = stored_name(file.name)
    if any(f.name == name for f in _files(client, node, storage, content)):
        raise ApiException(409, "pve.file_exists", name)
    send, direct = deliver(content)
    check_room(client, node, storage, file.stat().st_size, direct=direct)

    def job(task: Task) -> dict[str, Any]:
        def tell(part: float) -> None:
            task.report(0.98 * part, file.name)

        try:
            return {"volume": send(task, storage, file, tell)}
        except BaseException:
            with contextlib.suppress(ApiException):  # nothing half sent stays
                delete_file(client, node, f"{storage}:{content}/{name}")
            raise

    return job


def prepare_image_url(
    client: PveClient, node: str, storage: str, url: str, name: str, sha256: str
) -> Callable[[Task], dict[str, Any]]:
    """The server downloads the image itself."""
    remote.check_id(storage)
    if urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname:
        raise ApiException(422, "pve.bad_url", f"not a web address: {url}")
    if not _FILE_RE.match(name):
        raise ApiException(422, "pve.bad_image", f"invalid image name: {name}")
    form: dict[str, Any] = {"content": "iso", "url": url, "filename": name}
    if sha256:
        if not re.fullmatch(r"[0-9A-Fa-f]{64}", sha256):
            raise ApiException(422, "pve.bad_checksum", "a SHA-256 has 64 hexadecimal digits")
        form |= {"checksum": sha256.lower(), "checksum-algorithm": "sha256"}
    upid = client.post(f"{_base(node)}/storage/{storage}/download-url", form)

    def job(task: Task) -> dict[str, Any]:
        follow(client, upid, task, name)
        return {"volume": f"{storage}:iso/{name}"}

    return job


def delete_file(client: PveClient, node: str, volume: str) -> None:
    storage, _, rest = volume.partition(":")
    if rest.partition("/")[0] not in FILE_CONTENT:
        raise ApiException(422, "pve.bad_value", f"not a file sent there: {volume}")
    path = f"{_base(node)}/storage/{remote.check_id(storage)}/content/{quote(volume, safe='')}"
    client.wait(client.delete(path))


def accept_imports(client: PveClient, storage: str) -> None:
    """Let a storage hold the disk images a copy to the server goes through."""
    path = f"/storage/{remote.check_id(storage)}"
    current = client.get(path)
    content = [c for c in str(current.get("content", "")).split(",") if c]
    if "import" not in content:
        form = {"content": ",".join([*content, "import"]), "digest": current.get("digest")}
        client.put(path, form)


# Networks


def networks(client: PveClient, node: str) -> tuple[list[RemoteNetwork], str]:
    """The interfaces of the node, and the changes written but not applied yet."""
    answer = client.answer("GET", f"{_base(node)}/network")
    rows = [
        RemoteNetwork(
            name=str(n["iface"]),
            kind=str(n.get("type", "")),
            active=bool(n.get("active")),
            autostart=bool(n.get("autostart")),
            cidr=str(n.get("cidr") or ""),
            gateway=str(n.get("gateway") or ""),
            ports=str(n.get("bridge_ports") or n.get("slaves") or n.get("ovs_ports") or "").strip(),
            vlan_aware=bool(int(n.get("bridge_vlan_aware") or 0)),
            comment=str(n.get("comments") or "").strip(),
            editable=n.get("type") in EDITABLE,
        )
        for n in answer.get("data") or []
    ]
    order = {"bridge": 0, "OVSBridge": 0, "bond": 1, "vlan": 2}
    rows.sort(key=lambda n: (order.get(n.kind, 3), n.name))
    return rows, str(answer.get("changes") or "")


def _network_form(change: NetworkChange) -> tuple[dict[str, Any], list[str]]:
    """The fields of a bridge, and those it no longer has."""
    if change.ports and not _PORTS_RE.match(change.ports):
        raise ApiException(422, "pve.bad_value", f"invalid ports: {change.ports}")
    form: dict[str, Any] = {
        "type": "bridge",
        "autostart": int(change.autostart),
        "bridge_ports": change.ports or None,
        "cidr": change.cidr or None,
        "gateway": change.gateway or None,
        "bridge_vlan_aware": 1 if change.vlan_aware else None,
        "comments": change.comment or None,
    }
    try:
        if change.cidr:
            address = ipaddress.ip_interface(change.cidr)
            if "/" not in change.cidr:
                raise ValueError(f"{address}: the size of the network is missing")
        if change.gateway:
            ipaddress.ip_address(change.gateway)
    except ValueError as exc:
        raise ApiException(422, "pve.bad_address", str(exc)) from exc
    return form, [key for key, value in form.items() if value is None]


def check_iface(name: str) -> str:
    if not _IFACE_RE.match(name):
        raise ApiException(422, "pve.bad_iface", f"invalid network name: {name}")
    return name


def create_network(client: PveClient, node: str, name: str, change: NetworkChange) -> None:
    form, _absent = _network_form(change)
    client.post(f"{_base(node)}/network", {"iface": check_iface(name), **form})


def _editable(client: PveClient, node: str, name: str) -> RemoteNetwork:
    for network in networks(client, node)[0]:
        if network.name == name:
            if not network.editable:
                break
            return network
    raise ApiException(409, "pve.not_editable", f"{name} is not a bridge of {node}")


def update_network(client: PveClient, node: str, name: str, change: NetworkChange) -> None:
    _editable(client, node, name)
    form, absent = _network_form(change)
    if absent:
        form["delete"] = ",".join(absent)
    client.put(f"{_base(node)}/network/{name}", form)


def delete_network(client: PveClient, node: str, name: str) -> None:
    _editable(client, node, name)
    client.delete(f"{_base(node)}/network/{name}")


def apply_networks(client: PveClient, node: str) -> None:
    client.wait(client.put(f"{_base(node)}/network", {}))


def discard_networks(client: PveClient, node: str) -> None:
    client.delete(f"{_base(node)}/network")


# The node


def follow(client: PveClient, upid: Any, task: Task, step: str) -> None:
    """Wait for a task of the server, telling its progress; cancelled here, it stops there."""

    def tick() -> None:
        task.report(_progress(client, str(upid)) or task.progress, step)

    try:
        client.wait(upid, tick)
    except Cancelled:
        client.stop(str(upid))
        with contextlib.suppress(ApiException):  # it ends as a failed task
            client.wait(upid)
        raise


def _progress(client: PveClient, upid: str) -> float | None:
    try:
        return client.progress(upid)
    except ApiException:  # the task of someone else, or a server that is slow to answer
        return None


def tasks(client: PveClient, node: str) -> list[TaskRow]:
    """The latest tasks, those that run first."""
    rows = [
        TaskRow(
            id=str(t["upid"]),
            kind=str(t.get("type", "")),
            target=str(t.get("id") or ""),
            user=str(t.get("user", "")),
            started=int(t.get("starttime") or 0),
            ended=int(t["endtime"]) if t.get("endtime") else None,
            status=str(t.get("status") or ""),
            progress=None
            if t.get("endtime") or t.get("type") in _SCREENS
            else _progress(client, str(t["upid"])),
        )
        for t in client.get(f"{_base(node)}/tasks", limit=LATEST_TASKS, source="all") or []
    ]
    return sorted(rows, key=lambda t: (t.ended is not None, -t.started, t.id))


def log(client: PveClient, node: str) -> list[LogRow]:
    """The end of the system journal of the server, the latest line first."""
    lines = client.get(f"{_base(node)}/journal", lastentries=LATEST_LINES) or []
    # The first and the last are not lines: they say where to read on.
    return [LogRow(None, "", "", str(line)) for line in reversed(lines[1:-1])]


def power(client: PveClient, node: str, action: NodePower) -> None:
    client.post(f"{_base(node)}/status", {"command": action})
