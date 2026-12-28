"""What a VM keeps beside its disks: its UEFI variables and its TPM.

Without Secure Boot the variables are a qcow2 image, and snapshots go inside it
as in the disks. With it, QEMU itself guards them, in a JSON file no guest can
write; the TPM has a file too. Those two are copied for each snapshot.
"""

from __future__ import annotations

import contextlib
import json
import shutil
import struct
import tempfile
from pathlib import Path

from ..common import qemu_img
from ..errors import Failed
from . import firmware
from .command import Engine
from .store import Machine

# swtpm, which has the TPM on Linux, writes this before the same state: a backup
# made here opens there, and the other way round.
_HEADER = struct.Struct(">BBHHI")
_HEADER_VERSION, _HEADER_SINCE = 2, 1
# More than any state: a larger file is not one.
MAX_TPM = 4 * 1024 * 1024


def variables_name(name: str, *, secure_boot: bool) -> str:
    return f"{name}_VARS.{'json' if secure_boot else 'fd'}"


def tpm_name(name: str) -> str:
    return f"{name}_TPM.bin"


def is_ours(file: Path) -> bool:
    """Whether a file found beside a disk is what its name says."""
    if file.suffix == ".fd":
        return qemu_img.image_info(file, "qcow2") is not None
    if file.suffix == ".json":
        return _is_variables(file)
    return 0 < file.stat().st_size < MAX_TPM


def _is_variables(file: Path) -> bool:
    try:
        return isinstance(json.loads(file.read_bytes()).get("variables"), list)
    except (OSError, ValueError, AttributeError):
        return False


def plain_files(machine: Machine) -> list[Path]:
    """Those that hold no snapshot of their own."""
    files = [machine.nvram if machine.secure_boot else None, machine.tpm]
    return [Path(f) for f in files if f]


def copy_of(file: Path, snapshot: str) -> Path:
    return file.with_name(f"{file.name}.{snapshot}")


def keep(machine: Machine, snapshot: str) -> None:
    for file in plain_files(machine):
        if file.exists():
            shutil.copyfile(file, copy_of(file, snapshot))


def give_back(machine: Machine, snapshot: str) -> None:
    for file in plain_files(machine):
        copy = copy_of(file, snapshot)
        if copy.exists():
            shutil.copyfile(copy, file)
        else:
            file.unlink(missing_ok=True)  # there was none yet


def drop(machine: Machine, snapshot: str) -> None:
    for file in plain_files(machine):
        with contextlib.suppress(OSError):
            copy_of(file, snapshot).unlink(missing_ok=True)


def remove(machine: Machine) -> None:
    """Everything, with what a former setting left there."""
    for snapshot in [*machine.snapshots, *([machine.suspended] if machine.suspended else [])]:
        drop(machine, snapshot.name)
    files = {Path(f) for f in (machine.nvram, machine.tpm) if f}
    names = [variables_name(machine.name, secure_boot=s) for s in (True, False)]
    files |= {f.with_name(name) for f in files for name in (*names, tpm_name(machine.name))}
    for file in files:
        with contextlib.suppress(OSError):
            file.unlink(missing_ok=True)


def make_variables(machine: Machine, engine: Engine) -> None:
    """The UEFI variables of a VM that starts for the first time."""
    if machine.nvram is None or Path(machine.nvram).exists():
        return
    try:
        if machine.secure_boot:
            # With the keys of Microsoft, which also sign what starts Linux.
            shutil.copyfile(engine.secure_variables, machine.nvram)
            return
        with tempfile.TemporaryDirectory(prefix="kvmstudio-") as tmp:
            blank = Path(tmp) / "blank.fd"
            blank.write_bytes(firmware.blank_variables())
            # qcow2, so that snapshots keep them with the disks.
            qemu_img.convert(blank, "raw", Path(machine.nvram), "qcow2")
    except (qemu_img.QemuImgError, OSError) as exc:
        raise Failed("vm.nvram_failed", str(exc)) from exc


def copy_variables(source: Path, dest: Path, *, secure_boot: bool) -> None:
    if secure_boot:
        shutil.copyfile(source, dest)
    else:
        # A plain copy would bring the snapshots of the source along.
        qemu_img.convert(source, "qcow2", dest, "qcow2")


def export_variables(machine: Machine, dest: Path) -> bool | None:
    if machine.nvram is None or not Path(machine.nvram).exists():
        return None
    try:
        if machine.secure_boot:
            shutil.copyfile(machine.nvram, dest)
        else:
            qemu_img.convert(Path(machine.nvram), "qcow2", dest, "raw")
    except (qemu_img.QemuImgError, OSError):
        return False
    return True


def import_variables(machine: Machine, source: Path) -> bool:
    """False when they belong to another firmware, which would refuse them."""
    if machine.nvram is None:
        return False
    try:
        if machine.secure_boot:
            if not _is_variables(source):
                return False
            shutil.copyfile(source, machine.nvram)
        elif source.stat().st_size == firmware.SIZE:
            qemu_img.convert(source, "raw", Path(machine.nvram), "qcow2")
        else:
            return False
    except (qemu_img.QemuImgError, OSError):
        return False
    return True


def export_tpm(machine: Machine, dest: Path) -> bool | None:
    if machine.tpm is None or not Path(machine.tpm).exists():
        return None
    try:
        state = Path(machine.tpm).read_bytes()
        size = _HEADER.size + len(state)
        header = _HEADER.pack(_HEADER_VERSION, _HEADER_SINCE, _HEADER.size, 0, size)
        dest.write_bytes(header + state)
    except OSError:
        return False
    return True


def import_tpm(machine: Machine, source: Path) -> bool:
    if machine.tpm is None:
        return False
    try:
        if source.stat().st_size > MAX_TPM:
            return False
        data = source.read_bytes()
        _version, since, start, flags, size = _HEADER.unpack_from(data)
        # Flags: encrypted, with a secret that is not in the backup.
        if since > _HEADER_VERSION or flags or size != len(data) or not 0 < start < size:
            return False
        Path(machine.tpm).write_bytes(data[start:])
    except (OSError, struct.error):
        return False
    return True
