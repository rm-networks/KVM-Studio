"""The devices of a VM of an ESXi server, read and changed.

Drives are named by their place ("scsi0:1"), network cards by their rank
("net0"). Every change carries the version of the configuration it was decided
on: the server refuses it when someone else changed the VM since.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from ..errors import ApiException
from ..pve.hardware import NicOptions, OptionsChange, RemoteDrive, RemoteHardware, RemoteNic
from ..pve.vms import RemoteVm
from .client import EsxiClient, Ref, el, kind_of, number, text

GIB_KIB = 1024**2
FIRST_NIC = 4000
_BUSES = {
    "ParaVirtualSCSIController": "scsi",
    "VirtualLsiLogicController": "scsi",
    "VirtualLsiLogicSASController": "scsi",
    "VirtualBusLogicController": "scsi",
    "VirtualAHCIController": "sata",
    "VirtualIDEController": "ide",
    "VirtualNVMEController": "nvme",
}
# The controller added when a VM has none, and the drives it takes.
_NEW = {"scsi": "ParaVirtualSCSIController", "sata": "VirtualAHCIController"}
_SLOTS = {"scsi": 16, "sata": 30}
_SCSI_OWN_SLOT = 7
_MODELS = {"vmxnet3": "VirtualVmxnet3", "e1000e": "VirtualE1000e", "e1000": "VirtualE1000"}
_DATASTORE_RE = re.compile(r"^[^\x00-\x1f\[\]/\\]{1,80}$")
_ISO_RE = re.compile(r"^\[[^\x00-\x1f\[\]/\\]{1,80}\] [^\x00-\x1f]{1,1024}\.iso$", re.IGNORECASE)


def _bad(detail: str) -> ApiException:
    return ApiException(422, "pve.bad_value", detail)


def check_datastore(name: str) -> str:
    if not _DATASTORE_RE.match(name):
        raise _bad(f"invalid datastore: {name}")
    return name


def check_iso(volume: str) -> str:
    if not _ISO_RE.match(volume) or ".." in volume.split("/"):
        raise _bad(f"invalid ISO image: {volume}")
    return volume


def _change(operation: str, device: ET.Element, file: str | None = None) -> ET.Element:
    return el(
        "deviceChange",
        el("operation", operation),
        el("fileOperation", file) if file else None,
        device,
    )


def _iso_backing(volume: str | None) -> tuple[ET.Element, ET.Element]:
    """What is in a CD/DVD drive, and whether it is plugged."""
    if volume:
        backing = el(
            "backing", el("fileName", check_iso(volume)), kind="VirtualCdromIsoBackingInfo"
        )
    else:
        backing = el(
            "backing",
            el("deviceName", ""),
            el("useAutoDetect", False),
            el("exclusive", False),
            kind="VirtualCdromRemotePassthroughBackingInfo",
        )
    return backing, _plugged(volume is not None)


def _plugged(on: bool) -> ET.Element:
    return el(
        "connectable",
        el("startConnected", on),
        el("allowGuestControl", True),
        el("connected", on),
    )


def _network_backing(name: str) -> ET.Element:
    if not name:
        raise _bad("a network is needed")
    return el("backing", el("deviceName", name), kind="VirtualEthernetCardNetworkBackingInfo")


@dataclass
class Plan:
    """Changes to the devices of a VM, given those it has."""

    devices: list[ET.Element]
    changes: list[ET.Element] = field(default_factory=list)
    _next: int = -1

    def _key(self) -> int:
        self._next -= 1
        return self._next

    def _slot(self, bus: str) -> tuple[int, int]:
        """A free place on this bus: controller and unit; a controller is added if needed."""
        controllers = [d for d in self.devices if _BUSES.get(kind_of(d)) == bus]
        for controller in controllers:
            key = number(controller, "key")
            used = {number(d, "unitNumber") for d in self.devices if _on(d) == key}
            if bus == "scsi":
                used.add(_SCSI_OWN_SLOT)
            free = next((n for n in range(_SLOTS[bus]) if n not in used), None)
            if free is not None:
                return key, free
        if len(controllers) >= 4:
            raise ApiException(409, "esxi.no_slot", bus)
        numbers = {number(c, "busNumber") for c in controllers}
        controller = el(
            "device",
            el("key", self._key()),
            el("busNumber", min(set(range(4)) - numbers)),
            el("sharedBus", "noSharing") if bus == "scsi" else None,
            kind=_NEW[bus],
        )
        self.devices.append(controller)
        self.changes.append(_change("add", controller))
        return number(controller, "key"), 0

    def add_disk(self, bus: str, datastore: str, size_gib: int) -> None:
        self.new_disk(bus, datastore, size_gib * GIB_KIB)

    def new_disk(self, bus: str, datastore: str, size_kib: int) -> None:
        self._disk(bus, f"[{check_datastore(datastore)}]", size_kib, "create")

    def attach_disk(self, bus: str, file: str) -> None:
        """A disk that exists, "[datastore] folder/name.vmdk"."""
        self._disk(bus, file, 0, None)

    def _disk(self, bus: str, file: str, size_kib: int, operation: str | None) -> None:
        if bus not in _NEW:
            raise _bad(f"no {bus} bus on this server")
        controller, unit = self._slot(bus)
        disk = el(
            "device",
            el("key", self._key()),
            el(
                "backing",
                el("fileName", file),
                el("diskMode", "persistent"),
                el("thinProvisioned", True),
                kind="VirtualDiskFlatVer2BackingInfo",
            ),
            el("controllerKey", controller),
            el("unitNumber", unit),
            el("capacityInKB", size_kib),
            kind="VirtualDisk",
        )
        self.devices.append(disk)
        self.changes.append(_change("add", disk, operation))

    def add_cdrom(self, volume: str | None) -> None:
        controller, unit = self._slot("sata")
        cdrom = el(
            "device",
            el("key", self._key()),
            *_iso_backing(volume),
            el("controllerKey", controller),
            el("unitNumber", unit),
            kind="VirtualCdrom",
        )
        self.devices.append(cdrom)
        self.changes.append(_change("add", cdrom))

    def add_nic(self, model: str, network: str, *, connected: bool = True) -> None:
        if model not in _MODELS:
            raise _bad(f"no {model} card on this server")
        card = el(
            "device",
            el("key", self._key()),
            _network_backing(network),
            _plugged(connected),
            el("addressType", "generated"),
            kind=_MODELS[model],
        )
        self.changes.append(_change("add", card))


def _on(device: ET.Element) -> int | None:
    return number(device, "controllerKey") if device.find("controllerKey") is not None else None


def _is_nic(device: ET.Element) -> bool:
    # Known by its number: it has no address before the VM first starts.
    return FIRST_NIC <= number(device, "key") < FIRST_NIC + 1000


def _places(devices: list[ET.Element]) -> dict[str, ET.Element]:
    """The drives and cards by name."""
    controllers = {
        number(d, "key"): f"{_BUSES[kind_of(d)]}{number(d, 'busNumber')}"
        for d in devices
        if kind_of(d) in _BUSES
    }
    found = {}
    for device in devices:
        if kind_of(device) in ("VirtualDisk", "VirtualCdrom"):
            at = controllers.get(_on(device) or 0, "?")
            found[f"{at}:{number(device, 'unitNumber')}"] = device
        elif _is_nic(device):
            found[f"net{number(device, 'key') - FIRST_NIC}"] = device
    return found


@dataclass(frozen=True, slots=True)
class ExportedDisk:
    # The name an export gives it.
    key: str
    # Bytes the VM sees.
    size: int
    # Its data, "[datastore] folder/name-flat.vmdk", when one file holds it all.
    data: str | None


def _data_file(disk: ET.Element) -> str | None:
    file = text(disk, "backing/fileName")
    plain = kind_of(disk.find("backing")) == "VirtualDiskFlatVer2BackingInfo"  # type: ignore[arg-type]
    if not plain or disk.find("backing/parent") is not None or not file.endswith(".vmdk"):
        return None
    return f"{file.removesuffix('.vmdk')}-flat.vmdk"


def exported_disks(config: ET.Element) -> list[ExportedDisk]:
    found = config.findall("hardware/device")
    controllers = {
        number(d, "key"): f"{kind_of(d)}{number(d, 'busNumber')}"
        for d in found
        if kind_of(d) in _BUSES
    }
    return [
        ExportedDisk(
            f"{controllers.get(_on(d) or 0, '?')}:{number(d, 'unitNumber')}",
            number(d, "capacityInKB") * 1024,
            _data_file(d),
        )
        for d in found
        if kind_of(d) == "VirtualDisk"
    ]


def _drive(key: str, device: ET.Element) -> RemoteDrive:
    bus, file = key.rstrip("0123456789:"), text(device, "backing/fileName")
    if kind_of(device) == "VirtualCdrom":
        return RemoteDrive(key, "cdrom", bus, file, "")
    return RemoteDrive(key, "disk", bus, file, f"{number(device, 'capacityInKB') / GIB_KIB:g}G")


def _nic(key: str, device: ET.Element) -> RemoteNic:
    kind = kind_of(device)
    return RemoteNic(
        key=key,
        model=next((m for m, k in _MODELS.items() if k == kind), kind),
        mac=text(device, "macAddress"),
        bridge=text(device, "backing/deviceName"),
        vlan=None,  # belongs to the network
        firewall=False,
        connected=text(device, "connectable/startConnected") == "true",
    )


def _target(vm: RemoteVm) -> Ref:
    return "VirtualMachine", str(vm.vmid)


def _config(client: EsxiClient, vm: RemoteVm) -> ET.Element:
    config = client.get(_target(vm), "config").get("config")
    if config is None:
        raise ApiException(409, "esxi.unreadable", f"{vm.name}: no configuration")
    return config


def get(client: EsxiClient, vm: RemoteVm) -> RemoteHardware:
    config = _config(client, vm)
    cpus = number(config, "hardware/numCPU")
    cores = number(config, "hardware/numCoresPerSocket") or cpus  # 0: the server decides
    places = _places(config.findall("hardware/device"))
    return RemoteHardware(
        digest=text(config, "changeVersion"),
        memory_mib=number(config, "hardware/memoryMB"),
        sockets=max(1, cpus // cores),
        cores=cores,
        cpu="",
        display="",
        ostype=text(config, "guestFullName"),
        uefi=text(config, "firmware") == "efi",
        tpm=any(kind_of(d) == "VirtualTPM" for d in config.iterfind("hardware/device")),
        clipboard=False,
        agent=False,
        autostart=False,
        protection=False,
        notes=text(config, "annotation"),
        tags=[],
        boot=[],
        drives=[_drive(k, d) for k, d in places.items() if not k.startswith("net")],
        nics=[_nic(k, d) for k, d in places.items() if k.startswith("net")],
    )


def _set(client: EsxiClient, vm: RemoteVm, digest: str, *values: ET.Element | None) -> None:
    client.run(
        "ReconfigVM_Task", _target(vm), el("spec", el("changeVersion", digest or None), *values)
    )


def change(client: EsxiClient, vm: RemoteVm, digest: str, wanted: OptionsChange) -> None:
    from .vms import check_name

    cpus: list[ET.Element | None] = [None, None]
    if wanted.sockets is not None or wanted.cores is not None:
        now = get(client, vm)
        cores = wanted.cores or now.cores
        cpus = [
            el("numCPUs", cores * (wanted.sockets or now.sockets)),
            el("numCoresPerSocket", cores),
        ]
    _set(
        client,
        vm,
        digest,
        el("name", check_name(wanted.name)) if wanted.name is not None else None,
        el("annotation", wanted.notes) if wanted.notes is not None else None,
        *cpus,
        el("memoryMB", wanted.memory_mib) if wanted.memory_mib is not None else None,
    )


def _device(client: EsxiClient, vm: RemoteVm, key: str, *kinds: str) -> ET.Element:
    device = _places(_config(client, vm).findall("hardware/device")).get(key)
    if device is None or (kinds and kind_of(device) not in kinds):
        raise ApiException(404, "pve.no_device", key)
    return device


def _edited(
    device: ET.Element, *values: ET.Element, operation: str = "edit", file: str | None = None
) -> ET.Element:
    """The device as the server described it, with other values."""
    # Written by the server only.
    for name in ("deviceInfo", "capacityInBytes"):
        if (old := device.find(name)) is not None:
            device.remove(old)
    for value in values:
        old = device.find(value.tag)
        if old is None:
            raise _bad(f"{value.tag} cannot change")
        device[list(device).index(old)] = value
    return _change(operation, device, file)


def _added(client: EsxiClient, vm: RemoteVm, digest: str, plan: Plan) -> str:
    """Apply the plan; the name of what it added."""
    before = set(_places(_config(client, vm).findall("hardware/device")))
    _set(client, vm, digest, *plan.changes)
    after = _places(_config(client, vm).findall("hardware/device"))
    return next((key for key in after if key not in before), "")


def _plan(client: EsxiClient, vm: RemoteVm) -> Plan:
    return Plan(_config(client, vm).findall("hardware/device"))


def add_disk(
    client: EsxiClient, vm: RemoteVm, digest: str, bus: str, datastore: str, size_gib: int
) -> str:
    plan = _plan(client, vm)
    plan.add_disk(bus, datastore, size_gib)
    return _added(client, vm, digest, plan)


def add_cdrom(client: EsxiClient, vm: RemoteVm, digest: str, volume: str | None) -> str:
    plan = _plan(client, vm)
    plan.add_cdrom(volume)
    return _added(client, vm, digest, plan)


def add_nic(client: EsxiClient, vm: RemoteVm, digest: str, nic: NicOptions) -> str:
    plan = _plan(client, vm)
    plan.add_nic(nic.model, nic.bridge, connected=nic.connected)
    return _added(client, vm, digest, plan)


def resize(client: EsxiClient, vm: RemoteVm, digest: str, key: str, size_gib: int) -> None:
    disk = _device(client, vm, key, "VirtualDisk")
    size = size_gib * GIB_KIB
    if size <= number(disk, "capacityInKB"):
        raise ApiException(422, "esxi.only_grow", key)
    _set(client, vm, digest, _edited(disk, el("capacityInKB", size)))


def set_media(client: EsxiClient, vm: RemoteVm, digest: str, key: str, volume: str | None) -> None:
    cdrom = _device(client, vm, key, "VirtualCdrom")
    _set(client, vm, digest, _edited(cdrom, *_iso_backing(volume)))


def remove_drive(client: EsxiClient, vm: RemoteVm, digest: str, key: str, *, erase: bool) -> None:
    device = _device(client, vm, key, "VirtualDisk", "VirtualCdrom")
    if erase and kind_of(device) != "VirtualDisk":
        raise _bad(f"{key} is not a disk")
    gone = _edited(device, operation="remove", file="destroy" if erase else None)
    _set(client, vm, digest, gone)


def update_nic(client: EsxiClient, vm: RemoteVm, digest: str, key: str, nic: NicOptions) -> None:
    card = _device(client, vm, key)
    if not _is_nic(card):
        raise ApiException(404, "pve.no_device", key)
    if _MODELS.get(nic.model) != kind_of(card):
        raise ApiException(422, "esxi.nic_model", key)
    edit = _edited(card, _network_backing(nic.bridge), _plugged(nic.connected))
    _set(client, vm, digest, edit)


def remove_nic(client: EsxiClient, vm: RemoteVm, digest: str, key: str) -> None:
    card = _device(client, vm, key)
    if not _is_nic(card):
        raise ApiException(404, "pve.no_device", key)
    _set(client, vm, digest, _edited(card, operation="remove"))
