"""The QEMU command line of a virtual machine.

It is a list of arguments, never a line of text. Files are given as JSON
(-blockdev), where a comma in a name is only a comma.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..errors import Invalid
from ..types import DirectBoot
from .store import Card, Disk, Machine

# Free PCI Express slots, for the cards and disks added while the VM runs.
SPARE_PORTS = 8

DISK_DEVICES = {
    "virtio": "virtio-blk-pci",
    "scsi": "scsi-hd",
    "sata": "ide-hd",
    "ide": "ide-hd",
    "nvme": "nvme",
}
NIC_DEVICES = {
    "virtio": "virtio-net-pci",
    "e1000e": "e1000e",
    "rtl8139": "rtl8139",
    "vmxnet3": "vmxnet3",
}
VIDEO_DEVICES = {"virtio": "virtio-vga", "bochs": "VGA"}
# QEMU cannot restart a crashed guest by itself: it stops, and the backend resets it.
CRASH_ACTIONS = {"destroy": "shutdown", "restart": "pause", "preserve": "pause"}
VARIABLES = "variables"  # node name of the UEFI variables
# Controllers of 6 ports; q35 has one of its own.
SATA_PORTS = 6


@dataclass(frozen=True, slots=True)
class Sockets:
    """Where a running VM listens, in a folder only this account can open."""

    folder: Path
    uuid: str

    def _path(self, end: str) -> Path:
        return self.folder / f"{self.uuid.replace('-', '')}.{end}"

    @property
    def control(self) -> Path:
        return self._path("q")

    @property
    def display(self) -> Path:
        return self._path("v")

    @property
    def serial(self) -> Path:
        return self._path("s")

    @property
    def agent(self) -> Path:
        return self._path("a")

    def card(self, mac: str) -> Path:
        """The network the card is plugged into listens there."""
        return self.folder / f"{mac.replace(':', '')}.n"


@dataclass(frozen=True, slots=True)
class Engine:
    """How QEMU runs on this host."""

    accelerator: str  # "whpx", "tcg", or "kvm" for the tests on Linux
    cpu: str
    firmware: Path
    secure_firmware: Path
    secure_variables: Path
    # An AMD host tells the threads of a core by a function of its own.
    amd: bool = False


def node_name(target: str) -> str:
    return f"disk-{target}"


def device_id(target: str) -> str:
    return f"drive-{target}"


def card_id(mac: str) -> str:
    return f"nic-{mac.replace(':', '')}"


def blockdev(disk: Disk) -> dict[str, Any]:
    """The image of a drive, with exactly the backing files that were checked."""
    if disk.path is None:
        raise Invalid("vm.no_disk", f"{disk.target} has no file")
    writable = disk.device == "disk"
    node: dict[str, Any] = {
        "driver": disk.format,
        "node-name": node_name(disk.target),
        "read-only": not writable,
        "file": {"driver": "file", "filename": disk.path},
    }
    if writable:
        node["discard"] = "unmap"
        node["file"]["discard"] = "unmap"
    if disk.format == "qcow2":
        node["backing"] = _backing(disk.backing)
    return node


def _backing(chain: list[tuple[str, str]]) -> dict[str, Any] | None:
    if not chain:
        return None
    (top, fmt), *rest = chain
    node: dict[str, Any] = {
        "driver": fmt,
        "read-only": True,
        "file": {"driver": "file", "filename": top},
    }
    if fmt == "qcow2":
        node["backing"] = _backing(rest)
    return node


def netdev(card: Card, sockets: Sockets) -> dict[str, Any]:
    """The cable of a card: it reaches the network's switch, again when that one restarts."""
    return {
        "type": "stream",
        "id": card_id(card.mac),
        "server": False,
        "addr": {"type": "unix", "path": str(sockets.card(card.mac))},
        "reconnect-ms": 1000,
    }


def nic_device(card: Card, bus: str) -> dict[str, Any]:
    device: dict[str, Any] = {
        "driver": NIC_DEVICES[card.model],
        "id": f"{card_id(card.mac)}-dev",
        "netdev": card_id(card.mac),
        "mac": card.mac,
        "bus": bus,
    }
    # The legacy card is not PCI Express: it goes on the root bus.
    if card.model == "rtl8139":
        device["bus"] = "pcie.0"
    return device


def spare_port(index: int) -> str:
    return f"spare-{index}"


class _Builder:
    def __init__(self) -> None:
        self.args: list[str] = []
        self._ports = 0
        self._sata = 0

    def add(self, *args: str) -> None:
        self.args += args

    def json(self, option: str, value: dict[str, Any]) -> None:
        self.add(option, json.dumps(value, ensure_ascii=False))

    def port(self, name: str | None = None) -> str:
        """A new PCI Express slot."""
        self._ports += 1
        name = name or f"port-{self._ports}"
        self.json("-device", {
            "driver": "pcie-root-port", "id": name, "bus": "pcie.0",
            "chassis": self._ports, "slot": self._ports,
        })  # fmt: skip
        return name

    def sata(self) -> str:
        index, self._sata = self._sata, self._sata + 1
        controller, unit = divmod(index, SATA_PORTS)
        if controller == 0:
            return f"ide.{unit}"
        if unit == 0:
            self.json("-device", {"driver": "ich9-ahci", "id": f"ahci{controller}"})
        return f"ahci{controller}.{unit}"


def build(machine: Machine, engine: Engine, sockets: Sockets) -> list[str]:
    """The arguments after the name of the program."""
    b = _Builder()
    b.add("-name", machine.name.replace(",", ",,"), "-uuid", machine.uuid)
    b.add("-machine", f"{machine.machine},vmport=off,hpet=off")
    cpu = engine.cpu
    if machine.threads > 1 and engine.amd:
        cpu += ",topoext=on"  # without it, the guest takes each thread for a core
    b.add("-accel", engine.accelerator, "-cpu", cpu)
    b.add("-m", f"{machine.memory_mib}M")
    cores = machine.vcpus // machine.threads
    b.add("-smp", f"{machine.vcpus},sockets=1,cores={cores},threads={machine.threads}")
    b.add("-nodefaults", "-no-user-config", "-display", "none")
    b.add("-rtc", "base=" + ("localtime" if _is_windows(machine) else "utc") + ",driftfix=slew")

    b.add("-chardev", _listen("control", sockets.control), "-mon", "chardev=control,mode=control")
    b.add("-vnc", "unix:" + str(sockets.display).replace(",", ",,"))
    b.add("-action", _actions(machine))
    b.add("-boot", f"menu={'on' if machine.boot_menu else 'off'},splash-time=3000,strict=on")

    if machine.nvram is not None and machine.secure_boot:
        b.json("-blockdev", {"driver": "raw", "node-name": "firmware", "read-only": True,
               "file": {"driver": "file", "filename": str(engine.secure_firmware)}})  # fmt: skip
        b.add("-machine", "pflash0=firmware")
        # The guest asks QEMU to change a variable, and QEMU checks the signature:
        # the firmware could not do it alone without a mode Windows does not offer.
        b.json("-device", {"driver": "uefi-vars-x64", "jsonfile": machine.nvram})
    elif machine.nvram is not None:
        for node in (
            {"driver": "raw", "node-name": "firmware", "read-only": True,
             "file": {"driver": "file", "filename": str(engine.firmware)}},
            {"driver": "qcow2", "node-name": VARIABLES, "backing": None,
             "file": {"driver": "file", "filename": machine.nvram}},
        ):  # fmt: skip
            b.json("-blockdev", node)
        b.add("-machine", f"pflash0=firmware,pflash1={VARIABLES}")

    if machine.tpm is not None:
        b.add("-tpmdev", f"libtpms,id=tpm,path={machine.tpm.replace(',', ',,')}")
        b.json("-device", {"driver": "tpm-crb", "tpmdev": "tpm"})

    ranks = {ident: rank for rank, ident in enumerate(machine.boot, 1)}
    if any(d.bus == "scsi" for d in machine.disks):
        b.json("-device", {"driver": "virtio-scsi-pci", "id": "scsi", "bus": b.port()})
    for disk in machine.disks:
        _drive(b, disk, ranks.get((disk.device, disk.target)))
    for card in machine.nics:
        b.json("-netdev", netdev(card, sockets))
        device = nic_device(card, "pcie.0" if card.model == "rtl8139" else b.port())
        if (rank := ranks.get(("nic", card.mac))) is not None:
            device["bootindex"] = rank
        b.json("-device", device)
    for index in range(SPARE_PORTS):
        b.port(spare_port(index))

    b.json("-device", {"driver": VIDEO_DEVICES[machine.video], "id": "video"})
    b.json("-device", {"driver": "qemu-xhci", "id": "usb", "p2": 15, "p3": 15})
    b.json("-device", {"driver": "usb-tablet", "id": "tablet", "bus": "usb.0"})
    b.json("-device", {"driver": "virtio-serial-pci", "id": "channels"})
    clipboard = "on" if machine.clipboard else "off"
    b.add("-chardev", f"qemu-vdagent,id=vdagent,name=vdagent,clipboard={clipboard},mouse=on")
    b.json("-device", {"driver": "virtserialport", "chardev": "vdagent", "bus": "channels.0",
                       "name": "com.redhat.spice.0"})  # fmt: skip
    b.add("-chardev", _listen("agent", sockets.agent))
    b.json("-device", {"driver": "virtserialport", "chardev": "agent", "bus": "channels.0",
                       "name": "org.qemu.guest_agent.0"})  # fmt: skip
    if machine.serial:
        b.add("-chardev", _listen("serial", sockets.serial))
        b.json("-device", {"driver": "isa-serial", "chardev": "serial"})
    b.json("-device", {"driver": "virtio-rng-pci"})
    b.json("-device", {"driver": "virtio-balloon-pci", "id": "balloon"})
    return b.args


def direct_boot(boot: DirectBoot) -> list[str]:
    """This kernel, once: the VM ends where it would restart."""
    return ["-kernel", str(boot.kernel), "-initrd", str(boot.initrd),
            "-append", boot.command_line, "-action", "reboot=shutdown"]  # fmt: skip


def _drive(b: _Builder, disk: Disk, rank: int | None) -> None:
    device: dict[str, Any] = {"id": device_id(disk.target)}
    if disk.path is not None:
        b.json("-blockdev", blockdev(disk))
        device["drive"] = node_name(disk.target)
    if disk.device == "cdrom":
        device |= {"driver": "ide-cd", "bus": b.sata()}
    else:
        device["driver"] = DISK_DEVICES[disk.bus]
        if disk.bus in ("sata", "ide"):
            device["bus"] = b.sata()
        elif disk.bus == "scsi":
            device["bus"] = "scsi.0"
        else:
            device["bus"] = b.port()
        if disk.bus == "nvme":
            device["serial"] = disk.target
    if rank is not None:
        device["bootindex"] = rank
    b.json("-device", device)


def _is_windows(machine: Machine) -> bool:
    from ..profiles import PROFILES

    profile = PROFILES.get(machine.metadata.get("profile", ""))
    return profile is not None and profile.family == "windows"


def _actions(machine: Machine) -> str:
    reboot = "shutdown" if machine.on_reboot == "destroy" else "reset"
    return f"reboot={reboot},shutdown=poweroff,panic={CRASH_ACTIONS[machine.on_crash]}"


def _listen(name: str, path: Path) -> str:
    return f"socket,id={name},path={str(path).replace(',', ',,')},server=on,wait=off"
