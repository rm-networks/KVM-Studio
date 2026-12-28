"""The devices and options of a VM of a Proxmox VE server.

Every change carries the digest of the configuration it was decided on: the
server refuses it when someone else changed the VM since.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Literal

from ..errors import ApiException
from .client import PveClient
from .vms import Bus, RemoteVm, check_id, check_name, path_of, properties

NicModel = Literal["virtio", "e1000", "e1000e", "rtl8139", "vmxnet3"]
DriveKind = Literal["disk", "cdrom", "cloudinit", "efi", "tpm", "unused"]
DiskFormat = Literal["raw", "qcow2"]
NIC_MODELS = ("virtio", "e1000", "e1000e", "rtl8139", "vmxnet3")
# Highest number of drives Proxmox VE takes on each bus.
SLOTS: dict[str, int] = {"scsi": 31, "virtio": 16, "sata": 6, "ide": 4}
MAX_NICS = 32
_DRIVE_RE = re.compile(r"^(?:(ide|sata|scsi|virtio)\d{1,2}|efidisk0|tpmstate0|unused\d{1,3})$")
_NIC_RE = re.compile(r"^net\d{1,2}$")
_MAC_RE = re.compile(r"^[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}$")
_CPU_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_TAG_RE = re.compile(r"^[a-z0-9_][a-z0-9_.+-]*$")
VOLUME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*:[^\s,;]+$")
# Displays whose cursor the console draws itself: the mouse feels local.
DISPLAYS = ("std", "virtio", "qxl", "vmware", "cirrus", "virtio-gl", "none")


@dataclass(frozen=True, slots=True)
class RemoteDrive:
    key: str
    kind: DriveKind
    bus: str
    volume: str
    size: str


@dataclass(frozen=True, slots=True)
class RemoteNic:
    key: str
    model: str
    mac: str
    bridge: str
    vlan: int | None
    firewall: bool
    connected: bool


@dataclass(slots=True)
class RemoteHardware:
    digest: str
    memory_mib: int
    sockets: int
    cores: int
    cpu: str
    display: str
    ostype: str
    uefi: bool
    tpm: bool
    clipboard: bool
    agent: bool
    autostart: bool
    protection: bool
    notes: str
    tags: list[str]
    boot: list[str]
    drives: list[RemoteDrive] = field(default_factory=list)
    nics: list[RemoteNic] = field(default_factory=list)
    # Settings that wait for the VM to be powered off and started again.
    pending: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class OptionsChange:
    """What is None stays as it is."""

    name: str | None = None
    memory_mib: int | None = None
    sockets: int | None = None
    cores: int | None = None
    cpu: str | None = None
    display: str | None = None
    agent: bool | None = None
    autostart: bool | None = None
    protection: bool | None = None
    notes: str | None = None
    tags: list[str] | None = None
    boot: list[str] | None = None


@dataclass(frozen=True, slots=True)
class DriveOptions:
    """Of a new disk."""

    format: DiskFormat | None = None
    # TRIM from the guest gives room back to the storage; ssd: shown as one.
    discard: bool = False
    ssd: bool = False


@dataclass(frozen=True, slots=True)
class NicOptions:
    model: NicModel = "virtio"
    bridge: str = ""
    vlan: int | None = None
    firewall: bool = False
    connected: bool = True


def _bad(detail: str) -> ApiException:
    return ApiException(422, "pve.bad_value", detail)


def _kind(key: str, volume: str, values: dict[str, str]) -> DriveKind:
    if key.startswith("unused"):
        return "unused"
    if key == "efidisk0":
        return "efi"
    if key == "tpmstate0":
        return "tpm"
    if "cloudinit" in volume:
        return "cloudinit"
    return "cdrom" if values.get("media") == "cdrom" or volume in ("none", "cdrom") else "disk"


def _order(key: str) -> tuple[str, int]:
    name = key.rstrip("0123456789")
    return name, int(key[len(name) :] or 0)


def _raw(client: PveClient, vm: RemoteVm) -> dict[str, Any]:
    raw: dict[str, Any] = client.get(f"{path_of(vm)}/config")
    return raw


def parse(raw: dict[str, Any]) -> RemoteHardware:
    _vga, vga = properties(str(raw.get("vga", "")))
    agent, agent_values = properties(str(raw.get("agent", "0")))
    cpu, cpu_values = properties(str(raw.get("cpu", "kvm64")))
    boot = properties(str(raw.get("boot", "")))[1].get("order", "")
    found = RemoteHardware(
        digest=str(raw.get("digest", "")),
        memory_mib=int(properties(str(raw.get("memory", 512)))[0] or 512),
        sockets=int(raw.get("sockets", 1)),
        cores=int(raw.get("cores", 1)),
        cpu=cpu or cpu_values.get("cputype", ""),
        display=_vga or vga.get("type", "std"),
        ostype=str(raw.get("ostype", "other")),
        uefi=raw.get("bios") == "ovmf",
        tpm="tpmstate0" in raw,
        clipboard=vga.get("clipboard") == "vnc",
        agent=(agent or agent_values.get("enabled")) == "1",
        autostart=str(raw.get("onboot", 0)) == "1",
        protection=str(raw.get("protection", 0)) == "1",
        notes=str(raw.get("description", "")).strip(),
        tags=[t for t in re.split(r"[;, ]", str(raw.get("tags", ""))) if t],
        boot=[key for key in boot.split(";") if key],
    )
    for key in sorted((k for k in raw if _DRIVE_RE.match(k)), key=_order):
        volume, values = properties(str(raw[key]))
        volume = volume or values.get("file", "")
        kind = _kind(key, volume, values)
        if kind == "cdrom" and volume in ("none", "cdrom"):
            volume = ""
        bus = key.rstrip("0123456789") if kind != "unused" else ""
        found.drives.append(RemoteDrive(key, kind, bus, volume, values.get("size", "")))
    for key in sorted((k for k in raw if _NIC_RE.match(k)), key=_order):
        _first, values = properties(str(raw[key]))
        model = next((m for m in values if m in NIC_MODELS), "virtio")
        tag = values.get("tag", "")
        found.nics.append(
            RemoteNic(
                key=key,
                model=model,
                mac=values.get(model) or values.get("macaddr", ""),
                bridge=values.get("bridge", ""),
                vlan=int(tag) if tag.isdigit() else None,
                firewall=values.get("firewall") == "1",
                connected=values.get("link_down") != "1",
            )
        )
    return found


def get(client: PveClient, vm: RemoteVm) -> RemoteHardware:
    found = parse(_raw(client, vm))
    found.pending = [
        str(row["key"])
        for row in client.get(f"{path_of(vm)}/pending") or []
        if "pending" in row or row.get("delete")
    ]
    return found


def _set(client: PveClient, vm: RemoteVm, digest: str, form: dict[str, Any]) -> None:
    # POST: disks take time to make, the server answers with a task.
    client.wait(client.post(f"{path_of(vm)}/config", {**form, "digest": digest}))


def _free(raw: dict[str, Any], prefix: str, slots: int) -> str:
    for number in range(slots):
        if f"{prefix}{number}" not in raw:
            return f"{prefix}{number}"
    raise ApiException(409, "pve.too_many_disks", f"no free place on {prefix}")


def _drive_of(raw: dict[str, Any], key: str) -> str:
    if not _DRIVE_RE.match(key) or key not in raw:
        raise ApiException(404, "pve.no_device", f"no drive {key}")
    return str(raw[key])


def change(client: PveClient, vm: RemoteVm, digest: str, wanted: OptionsChange) -> None:
    form: dict[str, Any] = {}
    absent: list[str] = []
    if wanted.name is not None:
        form["name"] = check_name(wanted.name)
    if wanted.memory_mib is not None:
        form["memory"] = wanted.memory_mib
    if wanted.sockets is not None:
        form["sockets"] = wanted.sockets
    if wanted.cores is not None:
        form["cores"] = wanted.cores
    if wanted.agent is not None:
        form["agent"] = int(wanted.agent)
    if wanted.autostart is not None:
        form["onboot"] = int(wanted.autostart)
    if wanted.protection is not None:
        form["protection"] = int(wanted.protection)
    if wanted.notes is not None:
        form["description"] = wanted.notes
    if wanted.tags is not None:
        form["tags"] = tag_list(wanted.tags)
    if wanted.cpu is not None or wanted.display is not None or wanted.boot is not None:
        raw = _raw(client, vm)
        if wanted.cpu is not None:
            # The flags chosen on the server stay with the new model.
            _model, flags = properties(str(raw.get("cpu", "")))
            flags.pop("cputype", None)
            form["cpu"] = ",".join([check_cpu(wanted.cpu), *(f"{k}={v}" for k, v in flags.items())])
        if wanted.display is not None:
            form["vga"] = _display(str(raw.get("vga", "")), wanted.display)
        if wanted.boot is not None:
            for key in wanted.boot:
                if key not in raw or not (_DRIVE_RE.match(key) or _NIC_RE.match(key)):
                    raise _bad(f"cannot start from {key}")
            form["boot"] = f"order={';'.join(wanted.boot)}"
    for key, value in list(form.items()):
        if value == "":  # the server has no empty value, only an absent one
            absent.append(key)
            del form[key]
    if absent:
        form["delete"] = ",".join(absent)
    if form:
        client.put(f"{path_of(vm)}/config", {**form, "digest": digest})


def check_cpu(model: str) -> str:
    if not _CPU_RE.match(model):
        raise _bad(f"invalid processor: {model}")
    return model


def tag_list(tags: list[str]) -> str:
    for tag in tags:
        if not _TAG_RE.match(tag):
            raise _bad(f"invalid tag: {tag}")
    return ";".join(tags)


def _display(current: str, wanted: str) -> str:
    if wanted not in DISPLAYS:
        raise _bad(f"unknown display: {wanted}")
    first, values = properties(current)
    values.pop("type", None)
    # Copy and paste goes through the VNC console: not every display has it.
    if wanted in ("qxl", "none", "virtio-gl"):
        values.pop("clipboard", None)
    del first
    return ",".join([wanted, *(f"{k}={v}" for k, v in values.items())])


# Drives


def drive_text(volume: str, bus: str, options: DriveOptions) -> str:
    parts = [volume]
    if options.format:
        parts.append(f"format={options.format}")
    if options.discard:
        parts.append("discard=on")
    if options.ssd and bus != "virtio":  # virtio-blk has no such flag
        parts.append("ssd=1")
    return ",".join(parts)


def add_disk(
    client: PveClient,
    vm: RemoteVm,
    digest: str,
    *,
    bus: Bus,
    storage: str,
    size_gib: int,
    options: DriveOptions,
) -> str:
    key = _free(_raw(client, vm), bus, SLOTS[bus])
    text = drive_text(f"{check_id(storage)}:{size_gib}", bus, options)
    _set(client, vm, digest, {key: text})
    return key


def attach(client: PveClient, vm: RemoteVm, digest: str, key: str, bus: Bus) -> str:
    """Plug a disk that was detached before."""
    raw = _raw(client, vm)
    volume = _drive_of(raw, key)
    if not key.startswith("unused"):
        raise _bad(f"{key} is already plugged")
    place = _free(raw, bus, SLOTS[bus])
    _set(client, vm, digest, {place: volume})
    return place


def resize(client: PveClient, vm: RemoteVm, digest: str, key: str, size_gib: int) -> None:
    """Grow a disk; the server refuses to shrink one."""
    _drive_of(_raw(client, vm), key)
    form = {"disk": key, "size": f"{size_gib}G", "digest": digest}
    client.wait(client.put(f"{path_of(vm)}/resize", form))


def move_disk(
    client: PveClient, vm: RemoteVm, digest: str, key: str, storage: str, disk_format: str | None
) -> str:
    """To another storage, while the VM runs too; the task. The first copy is erased."""
    raw = _raw(client, vm)
    _drive_of(raw, key)
    if raw.get("parent"):
        # The server would leave the first copy to its snapshots.
        raise ApiException(409, "pve.moved_with_snapshots", key)
    form: dict[str, Any] = {
        "disk": key,
        "storage": check_id(storage),
        "digest": digest,
        "delete": 1,
    }
    if disk_format:
        form["format"] = disk_format
    return str(client.post(f"{path_of(vm)}/move_disk", form))


def remove_drive(client: PveClient, vm: RemoteVm, digest: str, key: str, *, erase: bool) -> None:
    """Take a drive out. erase: its data goes too, else the disk stays, unused."""
    raw = _raw(client, vm)
    volume, values = properties(_drive_of(raw, key))
    kind = _kind(key, volume, values)
    if erase and kind in ("disk", "cloudinit", "efi", "tpm", "unused"):
        if raw.get("digest") != digest:
            raise ApiException(409, "pve.refused", "the configuration changed")
        client.put(f"{path_of(vm)}/unlink", {"idlist": key, "force": 1})
        return
    _set(client, vm, digest, {"delete": key})


def add_cdrom(client: PveClient, vm: RemoteVm, digest: str, volume: str | None) -> str:
    raw = _raw(client, vm)
    # q35 has no IDE bus to plug into while the VM runs; ide is what the server uses.
    key = _free(raw, "ide", SLOTS["ide"])
    _set(client, vm, digest, {key: _media(volume)})
    return key


def _media(volume: str | None) -> str:
    if volume is not None and not VOLUME_RE.match(volume):
        raise _bad(f"invalid disc image: {volume}")
    return f"{volume or 'none'},media=cdrom"


def set_media(client: PveClient, vm: RemoteVm, digest: str, key: str, volume: str | None) -> None:
    current, values = properties(_drive_of(_raw(client, vm), key))
    if _kind(key, current, values) != "cdrom":
        raise _bad(f"{key} is not a CD drive")
    _set(client, vm, digest, {key: _media(volume)})


# Network cards


def nic_text(options: NicOptions, mac: str = "") -> str:
    if mac and not _MAC_RE.match(mac):
        raise _bad(f"invalid MAC address: {mac}")
    parts = [f"{options.model}={mac}" if mac else options.model]
    if options.bridge:
        parts.append(f"bridge={check_id(options.bridge)}")
    if options.vlan:
        parts.append(f"tag={options.vlan}")
    if options.firewall:
        parts.append("firewall=1")
    if not options.connected:
        parts.append("link_down=1")
    return ",".join(parts)


def add_nic(client: PveClient, vm: RemoteVm, digest: str, options: NicOptions) -> str:
    key = _free(_raw(client, vm), "net", MAX_NICS)
    _set(client, vm, digest, {key: nic_text(options)})
    return key


def _nic_of(raw: dict[str, Any], key: str) -> dict[str, str]:
    if not _NIC_RE.match(key) or key not in raw:
        raise ApiException(404, "pve.no_device", f"no network card {key}")
    return properties(str(raw[key]))[1]


def update_nic(client: PveClient, vm: RemoteVm, digest: str, key: str, options: NicOptions) -> None:
    """The card keeps its MAC address, and what this program does not show."""
    values = _nic_of(_raw(client, vm), key)
    mac = next((values[m] for m in NIC_MODELS if m in values), values.get("macaddr", ""))
    shown = (*NIC_MODELS, "macaddr", "bridge", "tag", "firewall", "link_down", "model")
    others = [f"{k}={v}" for k, v in values.items() if k not in shown]
    _set(client, vm, digest, {key: ",".join([nic_text(options, mac), *others])})


def remove_nic(client: PveClient, vm: RemoteVm, digest: str, key: str) -> None:
    _nic_of(_raw(client, vm), key)
    _set(client, vm, digest, {"delete": key})
