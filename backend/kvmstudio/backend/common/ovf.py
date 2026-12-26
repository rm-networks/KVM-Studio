"""The OVF 1.0 descriptor of an exported VM.

Only hardware every hypervisor emulates is described: SATA disks and E1000
cards, which Windows and Linux both know without an extra driver.
"""

from __future__ import annotations

from dataclasses import dataclass

from lxml import etree

from ..profiles import Family
from ..types import Kept

OVF = "http://schemas.dmtf.org/ovf/envelope/1"
RASD = "http://schemas.dmtf.org/wbem/wscim/1/cim-schema/2/CIM_ResourceAllocationSettingData"
VSSD = "http://schemas.dmtf.org/wbem/wscim/1/cim-schema/2/CIM_VirtualSystemSettingData"
VMW = "http://www.vmware.com/schema/ovf"
# What a backup says besides, in a section other software is told to skip.
KEPT = "https://github.com/rm-networks/kvm-studio/ns/1.0"
NSMAP = {"ovf": OVF, "rasd": RASD, "vssd": VSSD, "vmw": VMW}
STREAM_OPTIMIZED = "http://www.vmware.com/interfaces/specifications/vmdk.html#streamOptimized"

# CIM_OperatingSystem.OsType, and the name VMware products read next to it.
_SYSTEMS: dict[Family, tuple[int, str]] = {
    "windows": (120, "windows9_64Guest"),
    "linux": (101, "other5xLinux64Guest"),
    "bsd": (78, "freebsd14_64Guest"),
    "other": (102, "otherGuest64"),
}
PORTS_PER_SATA = 30


@dataclass(frozen=True, slots=True)
class OvfDisk:
    file: str
    size: int
    capacity: int


@dataclass(frozen=True, slots=True)
class OvfVm:
    name: str
    family: Family
    vcpus: int
    memory_mib: int
    uefi: bool
    secure_boot: bool
    disks: list[OvfDisk]
    networks: list[str]
    notes: str = ""


def _q(ns: str, tag: str) -> str:
    return f"{{{ns}}}{tag}"


def _sub(parent: etree._Element, tag: str, text: str = "", **attrs: str) -> etree._Element:
    el = etree.SubElement(parent, _q(OVF, tag))
    for key, value in attrs.items():
        el.set(_q(OVF, key), value)
    if text:
        el.text = text
    return el


def _keep(refs: etree._Element, system: etree._Element, kept: Kept) -> None:
    section = etree.SubElement(
        system,
        _q(KEPT, "BackupSection"),
        nsmap={"kvmstudio": KEPT},
        profile=kept.profile,
        diskBus=kept.disk_bus,
        tpm="true" if kept.tpm else "false",
        threads=str(kept.threads),
    )
    section.set(_q(OVF, "required"), "false")
    _sub(section, "Info", "What KVM Studio needs to bring the virtual machine back as it was")
    for model, mac in kept.nics:
        etree.SubElement(section, _q(KEPT, "Card"), model=model, mac=mac)
    for kind, file in kept.files.items():
        _sub(refs, "File", href=file.name, id=kind, size=str(file.stat().st_size))
        etree.SubElement(section, _q(KEPT, "State"), kind=kind, fileRef=kind)


def build(vm: OvfVm, kept: Kept | None = None) -> bytes:
    root = etree.Element(_q(OVF, "Envelope"), nsmap=NSMAP)
    refs = _sub(root, "References")
    for i, disk in enumerate(vm.disks, 1):
        _sub(refs, "File", href=disk.file, id=f"file{i}", size=str(disk.size))
    section = _sub(root, "DiskSection")
    _sub(section, "Info", "Virtual disks")
    for i, disk in enumerate(vm.disks, 1):
        _sub(
            section, "Disk", capacity=str(disk.capacity), capacityAllocationUnits="byte",
            diskId=f"vmdisk{i}", fileRef=f"file{i}", format=STREAM_OPTIMIZED,
        )  # fmt: skip
    section = _sub(root, "NetworkSection")
    _sub(section, "Info", "Networks")
    for name in dict.fromkeys(vm.networks):
        _sub(_sub(section, "Network", name=name), "Description", name)

    system = _sub(root, "VirtualSystem", id=vm.name)
    _sub(system, "Info", "A virtual machine")
    _sub(system, "Name", vm.name)
    if vm.notes:
        notes = _sub(system, "AnnotationSection")
        _sub(notes, "Info", "Notes")
        _sub(notes, "Annotation", vm.notes)
    os_id, vmware_id = _SYSTEMS[vm.family]
    guest = _sub(system, "OperatingSystemSection", id=str(os_id))
    guest.set(_q(VMW, "osType"), vmware_id)
    _sub(guest, "Info", "Guest operating system")
    hardware = _sub(system, "VirtualHardwareSection")
    _sub(hardware, "Info", "Virtual hardware")
    head = _sub(hardware, "System")
    for tag, value in (
        ("ElementName", "Virtual Hardware Family"),
        ("InstanceID", "0"),
        ("VirtualSystemIdentifier", vm.name),
        ("VirtualSystemType", "vmx-14"),
    ):
        etree.SubElement(head, _q(VSSD, tag)).text = value

    count = 0

    def item(name: str, kind: int, **values: str) -> str:
        nonlocal count
        count += 1
        fields = {**values, "ElementName": name, "InstanceID": str(count),
                  "ResourceType": str(kind)}  # fmt: skip
        el = _sub(hardware, "Item")
        for tag in sorted(fields):  # the schema wants them in alphabetical order
            etree.SubElement(el, _q(RASD, tag)).text = fields[tag]
        return str(count)

    item(f"{vm.vcpus} virtual CPU(s)", 3, AllocationUnits="hertz * 10^6",
         VirtualQuantity=str(vm.vcpus))  # fmt: skip
    item(f"{vm.memory_mib} MB of memory", 4, AllocationUnits="byte * 2^20",
         VirtualQuantity=str(vm.memory_mib))  # fmt: skip
    controller = ""
    for i in range(len(vm.disks)):
        port = i % PORTS_PER_SATA
        if port == 0:
            number = i // PORTS_PER_SATA
            controller = item(f"SATA Controller {number}", 20, Address=str(number),
                              ResourceSubType="vmware.sata.ahci")  # fmt: skip
        item(f"Hard Disk {i + 1}", 17, AddressOnParent=str(port), Parent=controller,
             HostResource=f"ovf:/disk/vmdisk{i + 1}")  # fmt: skip
    for i, name in enumerate(vm.networks):
        item(f"Network adapter {i + 1}", 10, AddressOnParent=str(i), Connection=name,
             AutomaticAllocation="true", ResourceSubType="E1000")  # fmt: skip
    if vm.uefi:
        settings = {"firmware": "efi"}
        if vm.secure_boot:
            settings["bootOptions.efiSecureBootEnabled"] = "true"
        for key, value in settings.items():
            config = etree.SubElement(hardware, _q(VMW, "Config"))
            config.set(_q(OVF, "required"), "false")
            config.set(_q(VMW, "key"), key)
            config.set(_q(VMW, "value"), value)
    if kept is not None:
        _keep(refs, system, kept)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)
