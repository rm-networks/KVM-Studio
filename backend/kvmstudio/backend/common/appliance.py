"""A VM made elsewhere, read from an OVA file, an OVF descriptor or a lone disk (F-85).

The disks are read where they are, inside the archive too: an OVA is a plain
tar, whose members follow one another. What the descriptor asks for and that
has no equivalent here is told, never guessed silently.
"""

from __future__ import annotations

import hashlib
import re
import tarfile
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import get_args

from lxml import etree

from ...names import is_file_name
from ..errors import Failed, Invalid, NotFound
from ..profiles import PROFILES, DiskBus, NicModel
from ..types import Appliance, ApplianceNic, ForeignDisk, StateKind
from . import foreign
from .ovf import KEPT, OVF, RASD, VMW

MAX_TEXT = 4 * 1024 * 1024
MAX_MEMBERS = 1000
MAX_DISKS = 32
# Far more than the UEFI variables or the state of a TPM take.
MAX_STATE = 16 * 1024 * 1024
_MAC = re.compile(r"^[0-9a-f][02468ace](:[0-9a-f]{2}){5}$")
_VBOX = "http://www.virtualbox.org/ovf/machine"
_MANIFEST = re.compile(r"^\s*(SHA1|SHA256|SHA512)\s*\((.+)\)\s*=\s*([0-9a-fA-F]+)\s*$", re.I)

# CIM_ResourceAllocationSettingData.ResourceType
_CPU, _MEMORY, _NIC, _DISK = "3", "4", "10", "17"
# Made anew here whatever the source had: controllers, drives, display, input.
_KNOWN = {"1", "5", "6", "13", "14", "15", "16", "18", "20", "23", "24"}

# What the name of a system says, the first that matches.
_PROFILES = (
    (r"windows1[1-9]|windows 11|win11", "windows11"),
    (r"windows.*(srv|server)|windows20\d\d|win.*server", "windows-server"),
    (r"windows|win\d", "windows10"),
    (r"freebsd|pfsense|opnsense", "firewall"),
    (r"linux|debian|ubuntu|rhel|centos|fedora|suse|rocky|alma|oracle|photon|coreos|red ?hat",
     "linux"),
)  # fmt: skip
_UNITS = {"kilobytes": 10, "kb": 10, "megabytes": 20, "mb": 20, "gigabytes": 30, "gb": 30}


@dataclass(slots=True)
class _Files:
    """The files of the appliance: those of a folder, or the members of an archive."""

    folder: Path
    archive: Path | None = None
    members: dict[str, tuple[int, int]] = field(default_factory=dict)

    def disk(self, name: str) -> ForeignDisk:
        fmt = foreign.FORMATS.get(Path(name).suffix.lower())
        if fmt is None:
            raise Invalid("import.unsupported_disk", f"{name} is not a known disk image")
        return self.file(name, fmt)

    def file(self, name: str, fmt: str = "raw") -> ForeignDisk:
        if not is_file_name(name):
            raise Invalid("import.unsupported_disk", f"{name} is not a file name")
        if self.archive is not None:
            if name not in self.members:
                raise Invalid("import.missing_file", f"{name} is missing from {self.archive.name}")
            offset, size = self.members[name]
            return ForeignDisk(name, self.archive, fmt, size, 0, offset)
        path = self.folder / name
        if path.is_symlink() or not path.is_file():
            raise Invalid("import.missing_file", f"{path} is missing")
        return ForeignDisk(name, path, fmt, path.stat().st_size, 0)


def read(path: Path) -> Appliance:
    """What the file describes; Invalid when it cannot be imported."""
    if not path.is_file():
        raise NotFound("import.no_file", f"{path} is not a file")
    try:
        return _read(path)
    except (OSError, tarfile.TarError) as exc:
        raise Invalid("import.unreadable", f"{path.name}: {exc}") from exc


def _read(path: Path) -> Appliance:
    suffix = path.suffix.lower()
    if suffix == ".ovf":
        manifest = path.with_suffix(".mf")
        sums = _sums(_text(manifest)) if manifest.is_file() else {}
        return _described(_text(path), path.stem, _Files(path.parent), sums, path.name)
    if suffix == ".ova":
        return _archive(path)
    if suffix not in foreign.FORMATS:
        raise Invalid("import.unknown_file", f"{path.name} is neither an OVA, an OVF nor a disk")
    disk = _checked(_Files(path.parent).disk(path.name))
    # Nothing says how the system starts: its partition table does.
    uefi = foreign.has_gpt(disk)
    return Appliance(name=path.stem, disks=[disk], uefi=uefi, warnings=["disk_only"])


def _text(path: Path) -> bytes:
    if path.stat().st_size > MAX_TEXT:
        raise Invalid("import.unreadable", f"{path.name} is too large")
    return path.read_bytes()


def _archive(path: Path) -> Appliance:
    files = _Files(path.parent, path)
    descriptor: tuple[str, bytes] | None = None
    sums: dict[str, tuple[str, str]] = {}
    with tarfile.open(path, "r:") as tar:
        for count, member in enumerate(tar):
            if count >= MAX_MEMBERS:
                raise Invalid("import.unreadable", f"{path.name} holds too many files")
            # A sparse member is not stored as it is read.
            if not member.isreg() or member.issparse() or not is_file_name(member.name):
                continue
            files.members[member.name] = (member.offset_data, member.size)
            suffix = Path(member.name).suffix.lower()
            if suffix in (".ovf", ".mf") and member.size <= MAX_TEXT:
                stream = tar.extractfile(member)
                data = stream.read() if stream else b""
                if suffix == ".mf":
                    sums = _sums(data)
                elif descriptor is None:
                    descriptor = member.name, data
    if descriptor is None:
        raise Invalid("import.no_descriptor", f"{path.name} has no OVF descriptor")
    return _described(descriptor[1], path.stem, files, sums, descriptor[0])


def _sums(manifest: bytes) -> dict[str, tuple[str, str]]:
    found = {}
    for line in manifest.decode("utf-8", errors="replace").splitlines():
        if match := _MANIFEST.match(line):
            found[match[2]] = (match[1].lower(), match[3].lower())
    return found


def _checked(disk: ForeignDisk) -> ForeignDisk:
    foreign.check(disk)
    return replace(disk, capacity=foreign.capacity(disk))


def _parse(data: bytes, name: str) -> etree._Element:
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    try:
        root = etree.fromstring(data, parser=parser)
    except etree.XMLSyntaxError as exc:
        raise Invalid("import.unreadable", f"{name}: {exc}") from exc
    if root.getroottree().docinfo.internalDTD is not None or root.tag != f"{{{OVF}}}Envelope":
        raise Invalid("import.unreadable", f"{name} is not an OVF 1.x descriptor")
    return root


def _attr(element: etree._Element, name: str) -> str:
    return str(element.get(f"{{{OVF}}}{name}") or element.get(name) or "")


def _memory_mib(quantity: str, units: str) -> int:
    """ "byte * 2^20", or the names used before the standard settled."""
    text = units.lower().replace(" ", "")
    power = re.search(r"2\^(\d+)", text)
    shift = int(power[1]) if power else _UNITS.get(text, 20)
    return int(quantity) << shift >> 20 if 0 <= shift <= 40 else 0


def _described(
    data: bytes, fallback: str, files: _Files, sums: dict[str, tuple[str, str]], descriptor: str
) -> Appliance:
    root = _parse(data, descriptor)
    if descriptor in sums:
        kind, expected = sums[descriptor]
        if hashlib.new(kind, data).hexdigest() != expected:
            raise Failed("import.damaged", f"{descriptor} is not the file it was")
    o, r = f"{{{OVF}}}", f"{{{RASD}}}"
    systems = list(root.iter(f"{o}VirtualSystem"))
    if len(systems) != 1:
        raise Invalid("import.many_systems", f"{descriptor} describes {len(systems)} machines")
    system = systems[0]
    hrefs = {_attr(f, "id"): f for f in root.iterfind(f"{o}References/{o}File")}
    declared = {_attr(d, "diskId"): d for d in root.iterfind(f"{o}DiskSection/{o}Disk")}

    result = Appliance(name=(system.findtext(f"{o}Name") or _attr(system, "id") or fallback))
    result.notes = (system.findtext(f"{o}AnnotationSection/{o}Annotation") or "").strip()[:8000]
    result.system = _system(system)
    result.profile = next(
        (p for pattern, p in _PROFILES if re.search(pattern, result.system.lower())), "other"
    )
    if not sums:
        result.warnings.append("no_manifest")

    unknown: list[str] = []
    for item in system.iter(f"{o}Item", f"{o}StorageItem", f"{o}EthernetPortItem"):
        fields = {etree.QName(e).localname: (e.text or "").strip() for e in item}
        kind, name = fields.get("ResourceType", ""), fields.get("ElementName", "")
        quantity = fields.get("VirtualQuantity", "")
        if item.tag == f"{o}EthernetPortItem" or kind == _NIC:
            model = fields.get("ResourceSubType", "").lower()
            result.nics.append(ApplianceNic(fields.get("Connection", ""), _nic_model(model)))
        elif item.tag == f"{o}StorageItem" or kind == _DISK:
            result.disks.append(_disk(fields.get("HostResource", ""), declared, hrefs, files))
        elif kind == _CPU and quantity.isdigit():
            result.vcpus = max(1, int(quantity))
        elif kind == _MEMORY and quantity.isdigit():
            result.memory_mib = _memory_mib(quantity, fields.get("AllocationUnits", ""))
        elif kind not in _KNOWN and item.find(f"{r}ResourceType") is not None:
            unknown.append(name or f"type {kind}")
        if len(result.disks) > MAX_DISKS:
            raise Invalid("import.unreadable", f"{descriptor} has too many disks")
    result.ignored = unknown[:20]
    if not result.disks:
        raise Invalid("import.no_disk", f"{descriptor} has no disk")

    firmware = _settings(system)
    result.uefi = firmware.get("firmware", "").lower().startswith("efi")
    result.secure_boot = (
        result.uefi and firmware.get("bootoptions.efisecurebootenabled", "").lower() == "true"
    )
    _kept(system, hrefs, files, result)
    held = [*result.disks, *result.state.values()]
    result.sums = {d.name: sums[d.name] for d in held if d.name in sums}
    if sums and len(result.sums) < len({d.name for d in held}):
        result.warnings.append("no_manifest")
    return result


def _kept(
    system: etree._Element, hrefs: dict[str, etree._Element], files: _Files, result: Appliance
) -> None:
    """What our own backups say besides; anything unexpected there is left out."""
    section = system.find(f"{{{KEPT}}}BackupSection")
    if section is None:
        return
    if section.get("profile") in PROFILES:
        result.profile = str(section.get("profile"))
    result.disk_bus = next((b for b in get_args(DiskBus) if b == section.get("diskBus")), None)
    result.tpm = section.get("tpm") == "true"
    threads = str(section.get("threads"))
    if threads in ("2", "4", "8") and result.vcpus % int(threads) == 0:
        result.threads = int(threads)
    cards = section.findall(f"{{{KEPT}}}Card")
    if len(cards) == len(result.nics):
        for i, (nic, card) in enumerate(zip(result.nics, cards, strict=True)):
            mac = str(card.get("mac") or "").lower()
            result.nics[i] = ApplianceNic(
                nic.network,
                next((m for m in get_args(NicModel) if m == card.get("model")), nic.model),
                mac if _MAC.fullmatch(mac) else "",
            )
    for state in section.iterfind(f"{{{KEPT}}}State"):
        kind: StateKind | None = next(
            (k for k in get_args(StateKind) if k == state.get("kind")), None
        )
        file = hrefs.get(str(state.get("fileRef") or ""))
        if kind is None or file is None:
            continue
        found = files.file(_attr(file, "href"))
        if 0 < found.size <= MAX_STATE:
            result.state[kind] = found


def _nic_model(name: str) -> NicModel:
    if "vmxnet3" in name:
        return "vmxnet3"
    return "virtio" if "virtio" in name else "e1000e"


def _system(system: etree._Element) -> str:
    """The name of the guest system, as the most precise field has it."""
    section = system.find(f"{{{OVF}}}OperatingSystemSection")
    if section is None:
        return ""
    named = section.get(f"{{{VMW}}}osType") or ""
    description = section.findtext(f"{{{OVF}}}Description") or ""
    return " ".join(filter(None, (named, description.strip())))[:200]


def _settings(system: etree._Element) -> dict[str, str]:
    """Settings outside the standard: those of VMware, and the firmware for VirtualBox."""
    found = {
        str(c.get(f"{{{VMW}}}key") or "").lower(): str(c.get(f"{{{VMW}}}value") or "")
        for c in system.iter(f"{{{VMW}}}Config", f"{{{VMW}}}ExtraConfig")
    }
    for element in system.iter():
        # VirtualBox: <vbox:Machine>...<Firmware type="EFI"/>, in one of its two namespaces.
        if isinstance(element.tag, str) and etree.QName(element).localname == "Firmware":
            found.setdefault("firmware", str(element.get("type") or ""))
    return found


def _disk(
    resource: str,
    declared: dict[str, etree._Element],
    hrefs: dict[str, etree._Element],
    files: _Files,
) -> ForeignDisk:
    """ "ovf:/disk/vmdisk1", "/disk/vmdisk1" or "ovf:/file/file1"."""
    kind, _, identifier = resource.removeprefix("ovf:").strip("/").partition("/")
    if kind == "disk":
        disk = declared.get(identifier)
        if disk is None:
            raise Invalid("import.unreadable", f"unknown disk {resource}")
        if _attr(disk, "parentRef"):
            raise Invalid("import.unsafe_disk", f"{identifier} depends on another disk")
        identifier = _attr(disk, "fileRef")
        if not identifier:
            raise Invalid("import.unsupported_disk", f"{resource} is empty")
    file = hrefs.get(identifier)
    if file is None:
        raise Invalid("import.unreadable", f"unknown file {identifier}")
    if _attr(file, "compression") not in ("", "identity") or _attr(file, "chunkSize"):
        raise Invalid("import.unsupported_disk", f"{_attr(file, 'href')} is compressed or split")
    return _checked(files.disk(_attr(file, "href")))


def extract(file: ForeignDisk, dest: Path) -> None:
    with file.path.open("rb") as stream:
        stream.seek(file.offset or 0)
        data = stream.read(file.size)
    dest.touch(mode=0o600)
    dest.write_bytes(data)


def verify(disk: ForeignDisk, expected: tuple[str, str], on_read: Callable[[int], None]) -> None:
    """Compare a disk with the manifest; on_read hears how many bytes were read."""
    digest, left = hashlib.new(expected[0]), disk.size
    with disk.path.open("rb") as stream:
        stream.seek(disk.offset or 0)
        while left and (block := stream.read(min(left, 4 * 1024 * 1024))):
            digest.update(block)
            left -= len(block)
            on_read(len(block))
    if digest.hexdigest() != expected[1]:
        raise Failed("import.damaged", f"{disk.name} is not the file it was")
