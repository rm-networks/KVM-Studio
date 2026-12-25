"""The UEFI variables of a VM, given to or taken from another host as a raw image.

They hold the boot entries: a system that only registered itself there does
not start with fresh ones. Once a VM ran, its file belongs to QEMU.
"""

from __future__ import annotations

import contextlib
import os
import tempfile
from pathlib import Path

import libvirt

from ..common import qemu_img
from . import domain_xml, hidden_files
from .connection import LibvirtConnection


def _variables(conn: LibvirtConnection, uuid: str) -> tuple[Path, str, str | None] | None:
    """File, format and template of the variables; None for a BIOS VM."""

    def op(c: libvirt.virConnect) -> str:
        return c.lookupByUUIDString(uuid).XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE)

    root = domain_xml.parse(conn.run(op))
    nvram, path = root.find("os/nvram"), domain_xml.nvram_of(root)
    if nvram is None or not path:
        return None
    return Path(path), nvram.get("format", "raw"), nvram.get("template")


def export_variables(conn: LibvirtConnection, uuid: str, dest: Path) -> bool | None:
    """Write the variables to dest (raw); None without any yet, False on failure."""
    found = _variables(conn, uuid)
    if found is None:
        return None
    path, fmt, _template = found
    try:
        path.stat()
    except FileNotFoundError:
        return None  # it never ran
    except OSError:
        pass
    with tempfile.TemporaryDirectory(prefix=".efi-", dir=dest.parent) as tmp:
        source = path
        try:
            if not os.access(path, os.R_OK):
                source = copy = Path(tmp) / "variables"
                conn.run(lambda c: hidden_files.read(c, path, copy))
            qemu_img.convert(source, fmt, dest, "raw")
        except (libvirt.libvirtError, qemu_img.QemuImgError, OSError):
            dest.unlink(missing_ok=True)
            return False
    return True


def import_variables(conn: LibvirtConnection, uuid: str, source: Path) -> bool:
    """Start the VM with these variables; False when its firmware cannot use them."""
    found = _variables(conn, uuid)
    if found is None:
        return False
    path, fmt, template = found
    info = qemu_img.image_info(source, "raw")
    expected = qemu_img.image_info(Path(template), fmt) if template else None
    # Another size is another layout: the firmware would not start on it.
    if info is None or expected is None or info["virtual-size"] != expected["virtual-size"]:
        return False
    if path.exists():
        return False
    try:
        qemu_img.convert(source, "raw", path, fmt)
        path.chmod(0o600)
    except (qemu_img.QemuImgError, OSError):
        with contextlib.suppress(OSError):
            path.unlink()
        return False
    return True
