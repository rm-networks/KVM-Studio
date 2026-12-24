"""PCI devices of the host given to a VM (graphics cards, network cards, controllers).

The processor isolates groups of devices from each other (IOMMU groups), never
the devices of a group: a group is given whole or not at all, and the host must
not use any of it. libvirt takes the devices from their drivers when the VM
starts and gives them back when it stops.
"""

from __future__ import annotations

import re
from pathlib import Path

import libvirt
from lxml import etree

from ..errors import Conflict, NotFound
from ..types import PciDevice, PciGroup
from .connection import LibvirtConnection
from .hardware import domain_xml
from .usb import INPUT, MOUNTINFO, SWAPS, SYSFS, connected, read, read_mounts, read_swaps

_PARSER = etree.XMLParser(resolve_entities=False, remove_blank_text=True)
_ADDRESS = re.compile(r"^([0-9a-f]{4}):([0-9a-f]{2}):([0-9a-f]{2})\.([0-7])$")
# Bridges between buses: they stay with the host and isolate nothing by themselves.
_BUS_BRIDGE = "0604"
_KINDS = {
    "01": "storage",
    "02": "network",
    "03": "graphics",
    "04": "audio",
    "0c03": "usb",
    "0c04": "storage",
}
# What the computer itself runs on: host, ISA and other bridges, memory, SMBus.
_SYSTEM = ("05", "06", "08", "0c05", "0c80")


def _kind(code: str) -> str:
    if code.startswith(_SYSTEM):
        return "system"
    return _KINDS.get(code) or _KINDS.get(code[:2]) or "other"


def _uses(real: Path, code: str, blocks: list[tuple[str, Path]], mounts: dict[str, list[str]],
          swapped: set[str], sysfs: Path) -> list[str]:  # fmt: skip
    """What the host does with a device, in the names an administrator knows."""
    if _kind(code) == "system":
        return ["system"]
    uses = []
    if read(real / "boot_vga") == "1":
        uses.append("screen")
    for card in real.glob("**/net/*"):
        if connected(card):
            uses.append(card.name)
    if any(read(plugged) == INPUT for plugged in real.glob("**/bInterfaceClass")):
        uses.append("input")
    for name, path in blocks:
        if real not in path.parents:
            continue
        node = sysfs / "class" / "block" / name
        for part in [node, *(p for p in node.glob(f"{name}*") if (p / "partition").exists())]:
            held = any((part / "holders").glob("*"))
            if mounts.get(read(part / "dev")) or part.name in swapped or held:
                uses.append(part.name)
    return sorted(set(uses))


def host_groups(
    names: dict[str, str],
    sysfs: Path = SYSFS,
    mountinfo: Path = MOUNTINFO,
    swaps: Path = SWAPS,
) -> list[PciGroup]:
    """The groups that hold something a VM could use."""
    mounts, swapped = read_mounts(mountinfo), read_swaps(swaps)
    blocks = [
        (b.name, b.resolve())
        for b in (sysfs / "class" / "block").glob("*")
        if not (b / "partition").exists()
    ]
    groups = []
    for folder in (sysfs / "kernel" / "iommu_groups").glob("*"):
        group = PciGroup(id=int(folder.name))
        for link in sorted((folder / "devices").glob("*")):
            code = read(link / "class").removeprefix("0x")[:4]
            if code == _BUS_BRIDGE or not _ADDRESS.match(link.name):
                continue
            group.devices.append(PciDevice(link.name, names.get(link.name, link.name), _kind(code)))
            group.in_use += _uses(link.resolve(), code, blocks, mounts, swapped, sysfs)
        group.in_use = sorted(set(group.in_use))
        if any(d.kind != "system" for d in group.devices):
            groups.append(group)
    return sorted(groups, key=lambda g: (bool(g.in_use), g.id))


def _names(c: libvirt.virConnect) -> dict[str, str]:
    """Address -> maker and model, as libvirt reads them from the system's list."""
    names = {}
    for device in c.listAllDevices(libvirt.VIR_CONNECT_LIST_NODE_DEVICES_CAP_PCI_DEV):
        root = etree.fromstring(device.XMLDesc(0).encode(), parser=_PARSER)
        cap = root.find("capability[@type='pci']")
        if cap is None:
            continue
        numbers = [int(cap.findtext(tag, "0")) for tag in ("domain", "bus", "slot", "function")]
        address = "{:04x}:{:02x}:{:02x}.{:x}".format(*numbers)
        said = [" ".join(cap.findtext(tag, "").split()) for tag in ("vendor", "product")]
        names[address] = " ".join(s for s in said if s) or address
    return names


def _address(hostdev: etree._Element) -> str | None:
    source = hostdev.find("source/address")
    if source is None:
        return None
    numbers = [int(source.get(key, "0"), 0) for key in ("domain", "bus", "slot", "function")]
    return "{:04x}:{:02x}:{:02x}.{:x}".format(*numbers)


def _given(root: etree._Element) -> dict[str, etree._Element]:
    found = {}
    for hostdev in root.iterfind("devices/hostdev[@type='pci']"):
        if (address := _address(hostdev)) is not None:
            found[address] = hostdev
    return found


def groups(conn: LibvirtConnection) -> list[PciGroup]:
    def op(c: libvirt.virConnect) -> list[PciGroup]:
        found = host_groups(_names(c))
        for dom in c.listAllDomains():
            given = _given(domain_xml(c, dom.UUIDString())[1])
            for group in found:
                if any(d.address in given for d in group.devices):
                    group.vms.append((dom.UUIDString(), dom.name()))
        return found

    return conn.run(op)


def _group(conn: LibvirtConnection, number: int) -> PciGroup:
    group = next((g for g in groups(conn) if g.id == number), None)
    if group is None:
        raise NotFound("pci.not_found", f"no group {number} of PCI devices")
    return group


def add(conn: LibvirtConnection, uuid: str, number: int) -> None:
    group = _group(conn, number)
    if group.in_use:
        raise Conflict("pci.in_use", ", ".join(group.in_use))

    def op(c: libvirt.virConnect) -> None:
        dom, root = domain_xml(c, uuid)
        if dom.isActive():
            raise Conflict("vm.not_shut_off", "Power the virtual machine off first")
        given = _given(root)
        for device in group.devices:
            parts = _ADDRESS.match(device.address)
            if device.address in given or parts is None:
                continue
            hostdev = etree.Element("hostdev", mode="subsystem", type="pci", managed="yes")
            root.find("devices").append(hostdev)  # type: ignore[union-attr]
            keys = ("domain", "bus", "slot", "function")
            values = {k: f"0x{v}" for k, v in zip(keys, parts.groups(), strict=True)}
            etree.SubElement(etree.SubElement(hostdev, "source"), "address", values)
        c.defineXML(etree.tostring(root).decode())

    conn.run(op)


def remove(conn: LibvirtConnection, uuid: str, address: str) -> None:
    """Take a device back, with the rest of its group: also one that is gone."""
    mates = next(
        (
            {d.address for d in g.devices}
            for g in groups(conn)
            if any(d.address == address for d in g.devices)
        ),
        {address},
    )

    def op(c: libvirt.virConnect) -> None:
        dom, root = domain_xml(c, uuid)
        if dom.isActive():
            raise Conflict("vm.not_shut_off", "Power the virtual machine off first")
        given = _given(root)
        if address not in given:
            raise NotFound("pci.not_given", f"{address} is not in this virtual machine")
        for mate in mates & given.keys():
            given[mate].getparent().remove(given[mate])  # type: ignore[union-attr]
        c.defineXML(etree.tostring(root).decode())

    conn.run(op)


def of_vm(conn: LibvirtConnection, uuid: str) -> list[PciDevice]:
    def op(c: libvirt.virConnect) -> list[PciDevice]:
        given = _given(domain_xml(c, uuid)[1])
        names = _names(c) if given else {}
        return [PciDevice(a, names.get(a, a), "other") for a in given]

    return conn.run(op)
