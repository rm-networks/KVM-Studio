"""The VMs of a Proxmox VE server: listing, power, creation, settings, console.

Its containers are listed with them: they share numbers, snapshots and the
terminal, but have no disk image to copy, no screen and no virtual hardware.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import quote

from ..errors import ApiException
from .client import PveClient
from .tags import Tag, chosen_colors, read_tags

MIB = 1024**2
GIB = 1024**3

State = Literal["running", "paused", "suspended", "shutoff", "unknown"]
Power = Literal["start", "shutdown", "reboot", "reset", "poweroff", "pause", "suspend", "resume"]
Bus = Literal["scsi", "virtio", "sata", "ide"]

_POWER: dict[Power, str] = {
    "start": "start",
    "shutdown": "shutdown",
    "reboot": "reboot",
    "reset": "reset",
    "poweroff": "stop",
    "pause": "suspend",
    "suspend": "suspend",  # to disk
    "resume": "resume",
}
_STATES: dict[str, State] = {
    "running": "running",
    "stopped": "shutoff",
    "paused": "paused",
    "prelaunch": "paused",
    "suspended": "suspended",
}
_DISK_KEY = re.compile(r"^(ide|sata|scsi|virtio)(\d+)$")
_NET_KEY = re.compile(r"^net(\d+)$")
# Identifiers put inside a property string: no comma, no equal sign.
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_VOLID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*:[^\s,;]+$")
_NAME_RE = re.compile(r"^(?=.{1,63}$)[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?$")
# Copy and paste through the console: needs spice-vdagent in the guest.
CLIPBOARD = "clipboard=vnc"


@dataclass(frozen=True, slots=True)
class RemoteVm:
    vmid: int
    name: str
    node: str
    state: State
    template: bool
    vcpus: int
    memory_mib: int
    # A Linux container (LXC), not a virtual machine.
    container: bool = False
    # Why the server holds it ("clone", "backup"...), empty when it does not.
    lock: str = ""
    tags: tuple[Tag, ...] = ()
    # Its cluster has another node it could go to.
    movable: bool = False


@dataclass(frozen=True, slots=True)
class RemoteDisk:
    key: str
    bus: Bus
    volume: str
    size: str


@dataclass(slots=True)
class RemoteConfig:
    """What the settings show, and what a copy to this computer needs."""

    name: str
    memory_mib: int
    sockets: int
    cores: int
    ostype: str
    uefi: bool
    secure_boot: bool
    tpm: bool
    clipboard: bool
    notes: str
    # Taken with each change: refused if someone else changed the VM since.
    digest: str
    disks: list[RemoteDisk] = field(default_factory=list)
    # Model and bridge of each card.
    nics: list[tuple[str, str]] = field(default_factory=list)
    macs: list[str] = field(default_factory=list)
    efi_volume: str | None = None


@dataclass(frozen=True, slots=True)
class Storage:
    name: str
    content: list[str]
    free: int
    total: int


@dataclass(slots=True)
class NodeResources:
    storages: list[Storage]
    bridges: list[str]
    isos: list[str]
    cpus: int
    memory_mib: int
    pools: list[str]
    cpu_models: list[str]
    next_id: int


@dataclass(slots=True)
class NewRemoteVm:
    node: str
    name: str
    ostype: str
    memory_mib: int
    cores: int
    storage: str
    disk_gib: int
    bus: Bus
    bridge: str | None
    nic_model: Literal["virtio", "e1000", "e1000e", "rtl8139", "vmxnet3"]
    iso: str | None
    uefi: bool
    secure_boot: bool
    tpm: bool
    start: bool
    # None: the next free number.
    vmid: int | None = None
    pool: str | None = None
    sockets: int = 1
    cpu: str = "x86-64-v2-AES"
    machine: Literal["q35", "i440fx"] = "q35"
    display: str = "std"
    disk_format: Literal["raw", "qcow2"] | None = None
    discard: bool = False
    ssd: bool = False
    vlan: int | None = None
    firewall: bool = False
    agent: bool = True
    autostart: bool = False
    tags: list[str] = field(default_factory=list)
    notes: str = ""


def check_id(value: str) -> str:
    if not _ID_RE.match(value):
        raise ApiException(422, "pve.bad_value", f"invalid name: {value}")
    return value


def check_name(name: str) -> str:
    """Proxmox VE only takes host names; dots separate valid labels."""
    if not all(_NAME_RE.match(label) for label in name.split(".")):
        raise ApiException(422, "pve.bad_name", f"invalid name for Proxmox VE: {name}")
    return name


def as_name(name: str) -> str:
    """The closest name Proxmox VE takes."""
    return re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-")[:63].strip("-") or "vm"


def properties(text: str) -> tuple[str, dict[str, str]]:
    """A property string: "local:1/disk.qcow2,size=4G" -> its first value and the others."""
    first, *rest = text.split(",")
    values = dict(part.partition("=")[::2] for part in rest)
    if "=" in first:
        key, _, value = first.partition("=")
        values[key] = value
        first = ""
    return first, values


def list_vms(client: PveClient) -> list[RemoteVm]:
    """Asked to each node: the list of the whole cluster is several seconds late."""
    rows: list[tuple[str, bool, dict[str, Any]]] = []
    online = nodes(client)
    for node in online:
        rows += [(node, False, row) for row in client.get(f"/nodes/{node}/qemu", full=1) or []]
        rows += [(node, True, row) for row in client.get(f"/nodes/{node}/lxc") or []]
    colors = chosen_colors(client) if any(row.get("tags") for _, _, row in rows) else {}
    found = []
    for node, container, row in rows:
        state, lock = str(row.get("status")), str(row.get("lock") or "")
        if state != "stopped":
            state = str(row.get("qmpstatus") or state)
        elif lock == "suspended":  # a state here, and not something to wait for
            state, lock = lock, ""
        found.append(
            RemoteVm(
                vmid=int(row["vmid"]),
                name=str(row.get("name") or f"{'CT' if container else 'VM'} {row['vmid']}"),
                node=node,
                state=_STATES.get(state, "unknown"),
                template=bool(row.get("template")),
                vcpus=int(row.get("cpus") or 0),
                memory_mib=int(row.get("maxmem") or 0) // MIB,
                container=container,
                lock=lock,
                tags=read_tags(str(row.get("tags") or ""), colors),
                movable=len(online) > 1 and not container and not row.get("template"),
            )
        )
    return sorted(found, key=lambda v: v.vmid)


def find(client: PveClient, vmid: int, *, containers: bool = False) -> RemoteVm:
    """containers: whether the operation makes sense for a container too."""
    for vm in list_vms(client):
        if vm.vmid == vmid:
            if vm.container and not containers:
                raise ApiException(409, "pve.container", f"{vm.name} is a container")
            return vm
    raise ApiException(404, "pve.no_vm", f"no virtual machine {vmid}")


def path_of(vm: RemoteVm) -> str:
    return f"/nodes/{vm.node}/{'lxc' if vm.container else 'qemu'}/{vm.vmid}"


def nodes(client: PveClient) -> list[str]:
    rows = client.get("/nodes") or []
    return sorted(str(n["node"]) for n in rows if n.get("status") == "online")


def config_of(client: PveClient, vm: RemoteVm) -> RemoteConfig:
    raw: dict[str, Any] = client.get(f"{path_of(vm)}/config")
    efi_volume, efi = properties(str(raw.get("efidisk0", "")))
    _vga, vga = properties(str(raw.get("vga", "")))
    config = RemoteConfig(
        name=str(raw.get("name") or vm.name),
        memory_mib=int(properties(str(raw.get("memory", 512)))[0] or 512),
        sockets=int(raw.get("sockets", 1)),
        cores=int(raw.get("cores", 1)),
        ostype=str(raw.get("ostype", "other")),
        uefi=raw.get("bios") == "ovmf",
        secure_boot=efi.get("pre-enrolled-keys") == "1",
        tpm="tpmstate0" in raw,
        clipboard=vga.get("clipboard") == "vnc",
        notes=str(raw.get("description", "")).strip(),
        digest=str(raw.get("digest", "")),
        efi_volume=efi_volume or None,
    )
    keys = [(m, k) for k in raw if (m := _DISK_KEY.match(k))]
    for match, key in sorted(keys, key=lambda x: (x[0][1], int(x[0][2]))):
        volume, values = properties(str(raw[key]))
        if values.get("media") == "cdrom" or volume in ("none", "cdrom") or "cloudinit" in volume:
            continue
        bus: Bus = match[1]  # type: ignore[assignment]
        config.disks.append(RemoteDisk(key, bus, volume, values.get("size", "")))
    # The disk the VM boots from comes first.
    order = properties(str(raw.get("boot", "")))[1].get("order", "").split(";")
    config.disks.sort(key=lambda d: order.index(d.key) if d.key in order else len(order))
    for key in sorted((k for k in raw if _NET_KEY.match(k)), key=lambda k: int(k[3:])):
        _first, values = properties(str(raw[key]))
        model = next((k for k in values if k in ("virtio", "e1000", "e1000e", "rtl8139",
                                                 "vmxnet3")), "virtio")  # fmt: skip
        config.nics.append((model, values.get("bridge", "")))
        config.macs.append(values.get(model) or values.get("macaddr", ""))
    return config


def power(client: PveClient, vm: RemoteVm, action: Power) -> Any:
    if vm.template:
        raise ApiException(409, "template.read_only", "A template can only be cloned")
    if vm.container and action not in ("start", "shutdown", "reboot", "poweroff"):
        raise ApiException(409, "pve.container", f"{vm.name} is a container")
    if vm.state == "suspended" and action == "resume":
        action = "start"
    form = {"todisk": 1} if action == "suspend" else None
    return client.post(f"{path_of(vm)}/status/{_POWER[action]}", form)


def set_lock(client: PveClient, vm: RemoteVm, locked: bool) -> None:
    """Hold a VM, or let it go: held, the server refuses to start it, change it or delete it.

    The server has no lock of its own for this: "backup" is the one an
    administrator gives with qm. It takes root@pam, and has nothing for containers.
    """
    if locked == bool(vm.lock):
        return
    form = {"lock": "backup"} if locked else {"delete": "lock", "skiplock": 1}
    client.put(f"{path_of(vm)}/config", form)


def enable_clipboard(client: PveClient, vm: RemoteVm) -> None:
    """Copy and paste in the console, from the next start of the VM."""
    raw = client.get(f"{path_of(vm)}/config")
    first, values = properties(str(raw.get("vga", "")))
    values.pop("clipboard", None)
    if first:
        values = {"type": first, **values}
    values.setdefault("type", "std")
    # Only these displays speak VNC with a clipboard.
    if values["type"] in ("none", "qxl", "qxl2", "qxl3", "qxl4") or "serial" in values["type"]:
        values["type"] = "std"
    text = ",".join([*(f"{k}={v}" for k, v in values.items()), CLIPBOARD])
    client.put(f"{path_of(vm)}/config", {"vga": text, "digest": raw.get("digest")})


def delete(client: PveClient, vm: RemoteVm) -> Any:
    if vm.state != "shutoff":
        raise ApiException(409, "vm.not_shut_off", "Power the virtual machine off first")
    return client.delete(path_of(vm), purge=1)


def make_template(client: PveClient, vm: RemoteVm) -> Any:
    if vm.state != "shutoff":
        raise ApiException(409, "vm.not_shut_off", "Power the virtual machine off first")
    return client.post(f"{path_of(vm)}/template")


def clone(
    client: PveClient,
    vm: RemoteVm,
    name: str,
    *,
    full: bool,
    vmid: int | None = None,
    storage: str | None = None,
    pool: str | None = None,
) -> tuple[int, Any]:
    """storage: where the disks of a full copy go; None: where they are now."""
    vmid = vmid or next_id(client)
    form: dict[str, Any] = {"newid": vmid, "name": check_name(name)}
    if vm.template:
        form["full"] = int(full)
    if storage:
        if vm.template and not full:
            raise ApiException(422, "pve.linked_storage", "A linked clone stays with its template")
        form["storage"] = check_id(storage)
    if pool:
        form["pool"] = check_id(pool)
    return vmid, client.post(f"{path_of(vm)}/clone", form)


def next_id(client: PveClient) -> int:
    return int(client.get("/cluster/nextid"))


def storage_rows(client: PveClient, node: str) -> list[dict[str, Any]]:
    """The storages that can be used, by name: the server gives them in any order."""
    rows = client.get(f"/nodes/{check_id(node)}/storage", enabled=1) or []
    return sorted(
        (r for r in rows if r.get("active")),
        key=lambda r: (str(r["storage"]).lower(), str(r["storage"])),
    )


def storages(client: PveClient, node: str) -> list[Storage]:
    return [
        Storage(
            name=str(s["storage"]),
            content=sorted(str(s.get("content", "")).split(",")),
            free=int(s.get("avail") or 0),
            total=int(s.get("total") or 0),
        )
        for s in storage_rows(client, node)
    ]


def pools(client: PveClient) -> list[str]:
    if not client.direct:
        return []
    return sorted(str(p["poolid"]) for p in client.get("/pools") or [])


def resources(client: PveClient, node: str) -> NodeResources:
    """What a new VM on this node can be given."""
    found = storages(client, node)
    base = f"/nodes/{node}"
    isos = [
        str(volume["volid"])
        for storage in found
        if client.direct and "iso" in storage.content
        for volume in client.get(f"{base}/storage/{storage.name}/content", content="iso") or []
    ]
    bridges = [str(n["iface"]) for n in client.get(f"{base}/network", type="any_bridge") or []]
    status = client.get(f"{base}/status")
    return NodeResources(
        storages=found,
        bridges=sorted(bridges),
        isos=sorted(isos),
        cpus=int(status["cpuinfo"]["cpus"]),
        memory_mib=int(status["memory"]["total"]) // MIB,
        pools=pools(client),
        cpu_models=sorted(
            str(c["name"]) for c in client.get(f"{base}/capabilities/qemu/cpu") or []
        ),
        next_id=next_id(client),
    )


def definition(new: NewRemoteVm) -> dict[str, Any]:
    """The settings of a new VM, without its disks."""
    from . import hardware

    form: dict[str, Any] = {
        "name": check_name(new.name),
        "ostype": new.ostype,
        "memory": new.memory_mib,
        "sockets": new.sockets,
        "cores": new.cores,
        "cpu": hardware.check_cpu(new.cpu),
        "scsihw": "virtio-scsi-single",
        "agent": int(new.agent),
        "vga": f"{new.display},{CLIPBOARD}",
    }
    if new.machine == "q35":  # i440fx is what a VM has without saying it
        form["machine"] = "q35"
    if new.display not in ("std", "virtio", "vmware", "cirrus"):
        raise ApiException(422, "pve.bad_value", f"unknown display: {new.display}")
    if new.autostart:
        form["onboot"] = 1
    if new.tags:
        form["tags"] = hardware.tag_list(new.tags)
    if new.notes:
        form["description"] = new.notes
    if new.pool:
        form["pool"] = check_id(new.pool)
    storage = check_id(new.storage)
    if new.uefi:
        form["bios"] = "ovmf"
        form["efidisk0"] = f"{storage}:1,efitype=4m,pre-enrolled-keys={int(new.secure_boot)}"
    if new.tpm:
        form["tpmstate0"] = f"{storage}:1,version=v2.0"
    if new.bridge:
        form["net0"] = hardware.nic_text(
            hardware.NicOptions(new.nic_model, new.bridge, new.vlan, new.firewall)
        )
    return form


def create(client: PveClient, new: NewRemoteVm) -> tuple[int, Any]:
    from . import hardware

    form = definition(new)
    disk = f"{new.bus}0"
    form[disk] = hardware.drive_text(
        f"{new.storage}:{new.disk_gib}",
        new.bus,
        hardware.DriveOptions(new.disk_format, new.discard, new.ssd),
    )
    order = [disk]
    if new.iso:
        if not _VOLID_RE.match(new.iso):
            raise ApiException(422, "pve.bad_value", f"invalid ISO image: {new.iso}")
        form["ide2"] = f"{new.iso},media=cdrom"
        order.append("ide2")
    form["boot"] = f"order={';'.join(order)}"
    vmid = new.vmid or next_id(client)
    form["vmid"] = vmid
    if new.start:
        form["start"] = 1
    return vmid, client.post(f"/nodes/{check_id(new.node)}/qemu", form)


@dataclass(frozen=True, slots=True)
class ConsoleTicket:
    """What opens one console: the server waits a few seconds for it."""

    path: str
    password: str
    # Set for a terminal: who opens it.
    user: str = ""
    # When it is not the server itself that shows it: address and port.
    at: tuple[str, int] | None = None


class ConsoleTickets:
    """Consoles asked for and not opened yet, each good once."""

    MAX = 32

    def __init__(self) -> None:
        self._tickets: dict[str, tuple[str, ConsoleTicket]] = {}

    def open(self, client: PveClient, server_id: str, vm: RemoteVm) -> tuple[str, str]:
        """The key our WebSocket takes, and the VNC password of the browser."""
        answer = client.post(f"{path_of(vm)}/vncproxy", {"websocket": 1, "generate-password": 1})
        query = f"port={int(answer['port'])}&vncticket={quote(str(answer['ticket']), safe='')}"
        ticket = ConsoleTicket(f"{path_of(vm)}/vncwebsocket?{query}", str(answer["password"]))
        return self.keep(server_id, ticket), ticket.password

    def open_terminal(self, client: PveClient, server_id: str, base: str) -> str:
        """base: a node (its shell) or a VM (its serial console)."""
        answer = client.post(f"{base}/termproxy", {})
        secret = str(answer["ticket"])
        query = f"port={int(answer['port'])}&vncticket={quote(secret, safe='')}"
        path = f"{base}/vncwebsocket?{query}"
        return self.keep(server_id, ConsoleTicket(path, secret, str(answer["user"])))

    def keep(self, server_id: str, ticket: ConsoleTicket) -> str:
        while len(self._tickets) >= self.MAX:
            self._tickets.pop(next(iter(self._tickets)))
        key = secrets.token_urlsafe(24)
        self._tickets[key] = (server_id, ticket)
        return key

    def take(self, key: str, server_id: str) -> ConsoleTicket | None:
        owner, ticket = self._tickets.pop(key, ("", None))
        return ticket if owner == server_id else None
