"""The state of the emulated TPM of a VM: the keys BitLocker relies on.

libvirt keeps it in a folder of its own, by the UUID of the VM, and gives it to
the account of swtpm at each start.
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import struct
from pathlib import Path

import libvirt

from . import domain_xml, hidden_files
from .connection import LibvirtConnection

_FILE = "tpm2-00.permall"
_SYSTEM = Path("/var/lib/libvirt/swtpm")
# What swtpm writes, then what libtpms does: its format, its mark, and the oldest
# format a library must know to read it.
_SWTPM, _LIBTPMS = struct.Struct(">BBHHI"), struct.Struct(">HIHIH")
_MARK = 0xAB364723
# The format each libtpms knows, by its version: 0.10 came with the fourth.
_LATEST, _FORMATS = 0x000A, {0x000A: 4}
_OLDER_FORMAT = 3


def _state(conn: LibvirtConnection, uuid: str) -> tuple[Path, bool] | None:
    """Its file, and whether it is kept in the usual way; None without an emulated TPM."""

    def op(c: libvirt.virConnect) -> str:
        return c.lookupByUUIDString(uuid).XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE)

    backend = domain_xml.parse(conn.run(op)).find("devices/tpm/backend[@type='emulator']")
    if backend is None:
        return None
    folder = _SYSTEM
    if conn.uri.rstrip("/").endswith("/session"):
        home = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
        folder = Path(home) / "libvirt/qemu/swtpm"
    usual = (
        backend.get("version", "2.0") == "2.0"
        and backend.find("source") is None  # somewhere else
        and backend.find("encryption") is None  # with a secret this computer keeps
    )
    return folder / uuid / "tpm2" / _FILE, usual


def export_state(conn: LibvirtConnection, uuid: str, dest: Path) -> bool | None:
    """Write the state to dest; None without any yet, False on failure."""
    found = _state(conn, uuid)
    if found is None:
        return None
    path, usual = found
    if not usual:
        return False
    if not path.parent.exists():
        return None  # it never ran
    try:
        conn.run(lambda c: hidden_files.read(c, path, dest))
    except (libvirt.libvirtError, OSError):
        with contextlib.suppress(OSError):
            dest.unlink()
        return False
    return True


def _format_here() -> int | None:
    """The format the libtpms of this computer knows; None when it cannot be told."""
    try:
        version = int(ctypes.CDLL("libtpms.so.0").TPMLIB_GetVersion()) >> 8
    except (OSError, AttributeError):
        return None
    return _FORMATS.get(version) if version >= _LATEST else _OLDER_FORMAT


def too_new(source: Path) -> bool:
    """Whether this state needs a newer libtpms than the one here: the VM would not start."""
    try:
        with source.open("rb") as file:
            data = file.read(64)
        _version, _since, start, encrypted, _size = _SWTPM.unpack_from(data)
        _tag, _length, _format, mark, needed = _LIBTPMS.unpack_from(data, start)
    except (OSError, struct.error):
        return False
    here = _format_here()
    return not encrypted and mark == _MARK and here is not None and needed > here


def import_state(conn: LibvirtConnection, uuid: str, source: Path) -> bool:
    """Give a VM that never ran this state; False when it cannot use it."""
    found = _state(conn, uuid)
    if found is None or not found[1] or found[0].parent.exists() or too_new(source):
        return False
    try:
        conn.run(lambda c: hidden_files.write(c, source, found[0]))
    except (libvirt.libvirtError, OSError):
        return False
    return True
