"""Disk images made elsewhere: checked by hand before QEMU opens one.

Some formats let an image name other files, which QEMU then reads: a VMDK
descriptor lists the files its data is in, a qcow2 image has a backing file.
In an image that came from outside, such a name could designate any file of
this computer, whose content would end up in the disk of the VM. So the name
is looked for here first, and an image that does not hold all its data is
refused, or limited to the files beside it.
"""

from __future__ import annotations

import json
import re
import struct
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

from ...names import is_file_name
from ..errors import Failed, Invalid
from ..types import ForeignDisk
from . import qemu_img

# Extension -> name of the format for QEMU.
FORMATS = {
    ".vmdk": "vmdk", ".vdi": "vdi", ".vhd": "vpc", ".vhdx": "vhdx",
    ".qcow2": "qcow2", ".qcow": "qcow2", ".raw": "raw", ".img": "raw",
}  # fmt: skip
SECTOR = 512
MAX_DESCRIPTOR = 64 * 1024
_EXTENT = re.compile(
    r'^\s*(?:RW|RDONLY|NOACCESS)\s+\d+\s+(FLAT|SPARSE|VMFS|VMFSSPARSE|ZERO)(?:\s+"([^"]*)")?',
    re.MULTILINE,
)
_PARENT = re.compile(r"^\s*parentCID\s*=\s*([0-9a-fA-F]+)", re.MULTILINE)
_NO_PARENT = "ffffffff"


def _refuse(name: str, why: str) -> Invalid:
    return Invalid("import.unsafe_disk", f"{name}: {why}")


def _vmdk(stream: BinaryIO, start: int, name: str, folder: Path | None) -> None:
    head = stream.read(SECTOR)
    if head.startswith(b"COWD"):
        return
    if head.startswith(b"KDMV"):
        capacity, _grain, place, sectors = struct.unpack_from("<QQQQ", head, 12)
        if capacity == 0:
            raise _refuse(name, "its data is in other files")
        if place == 0:
            return
        stream.seek(start + place * SECTOR)
        text = stream.read(min(sectors * SECTOR, MAX_DESCRIPTOR)).decode("latin-1")
        _no_parent(text, name)
        return
    if not head.startswith(b"# Disk DescriptorFile"):
        raise _refuse(name, "not a VMDK image")
    if folder is None:
        raise _refuse(name, "its data is in other files")
    text = (head + stream.read(MAX_DESCRIPTOR)).decode("latin-1")
    _no_parent(text, name)
    extents = _EXTENT.findall(text)
    if not extents:
        raise _refuse(name, "no data")
    for kind, file in extents:
        if kind == "ZERO":
            continue
        beside = folder / file
        if not is_file_name(file) or beside.is_symlink():
            raise _refuse(name, f"it reads {file}")
        if not beside.is_file():
            raise Invalid("import.missing_file", f"{beside} is missing")


def _no_parent(text: str, name: str) -> None:
    found = _PARENT.search(text)
    if found and found[1].lower() != _NO_PARENT:
        raise _refuse(name, "it only holds the changes made to another disk")


def _qcow2(stream: BinaryIO, name: str) -> None:
    head = stream.read(104).ljust(104, b"\0")
    if not head.startswith(b"QFI\xfb"):
        raise _refuse(name, "not a qcow2 image")
    version, backing = struct.unpack_from(">IQ", head, 4)
    features = struct.unpack_from(">Q", head, 72)[0] if version >= 3 else 0
    if backing:
        raise _refuse(name, "it only holds the changes made to another disk")
    if features & 4:
        raise _refuse(name, "its data is in other files")


def _vhd(stream: BinaryIO, start: int, size: int, name: str) -> None:
    stream.seek(start + max(0, size - SECTOR))
    footer = stream.read(SECTOR)
    if not footer.startswith(b"conectix"):
        raise _refuse(name, "not a VHD image")
    if struct.unpack_from(">I", footer, 60)[0] not in (2, 3):
        raise _refuse(name, "it only holds the changes made to another disk")


def check(disk: ForeignDisk) -> None:
    """Refuse a disk that is not what it says, or reads anything but itself."""
    start = disk.offset or 0
    with disk.path.open("rb") as stream:
        stream.seek(start)
        if disk.format == "vmdk":
            _vmdk(stream, start, disk.name, disk.path.parent if disk.offset is None else None)
        elif disk.format == "qcow2":
            _qcow2(stream, disk.name)
        elif disk.format == "vpc":
            _vhd(stream, start, disk.size, disk.name)
        elif disk.format == "vhdx" and stream.read(8) != b"vhdxfile":
            raise _refuse(disk.name, "not a VHDX image")
        elif disk.format == "vdi":
            head = stream.read(SECTOR).ljust(SECTOR, b"\0")
            if head[0x40:0x44] != b"\x7f\x10\xda\xbe":
                raise _refuse(disk.name, "not a VDI image")


def _source(disk: ForeignDisk) -> tuple[str, str | None]:
    """How qemu-img is told where the image is, and its format unless that says it."""
    if disk.offset is None:
        return str(disk.path), disk.format
    inside = {
        "driver": "raw",
        "offset": disk.offset,
        "size": disk.size // SECTOR * SECTOR,
        "file": {"driver": "file", "filename": str(disk.path)},
    }
    return "json:" + json.dumps({"driver": disk.format, "file": inside}), None


def capacity(disk: ForeignDisk) -> int:
    """Bytes the VM sees."""
    where, fmt = _source(disk)
    info = qemu_img.image_info(where, fmt)
    if info is None:
        raise Invalid("import.unreadable_disk", f"{disk.name} cannot be read")
    return int(info["virtual-size"])


def has_gpt(disk: ForeignDisk) -> bool:
    where, fmt = _source(disk)
    return qemu_img.has_gpt(where, fmt)


def convert(
    disk: ForeignDisk, dest: Path, on_progress: Callable[[float], None], fmt: str = "qcow2"
) -> None:
    check(disk)  # again: the file may have changed since it was shown
    where, source_fmt = _source(disk)
    try:
        qemu_img.convert_progress(
            where, source_fmt, dest, fmt, on_progress, options=qemu_img.OPTIONS.get(fmt)
        )
    except (qemu_img.QemuImgError, OSError) as exc:
        raise Failed("import.failed", f"{disk.name}: {exc}") from exc
