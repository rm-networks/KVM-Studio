"""Where QEMU is: beside the application, where the installer puts it."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from ..common.qemu_img import NO_WINDOW
from ..errors import Unsupported

SUFFIX = ".exe" if sys.platform == "win32" else ""


@dataclass(frozen=True, slots=True)
class Programs:
    qemu: Path
    qemu_img: Path
    firmware: Path
    # For Secure Boot: another build, whose variables QEMU guards, and their first content.
    secure_firmware: Path
    secure_variables: Path


def _folders() -> list[Path]:
    # <installation>/python/Lib/site-packages/..., or the sources of the project.
    beside = Path(sys.executable).resolve().parent.parent / "qemu"
    given = os.environ.get("KVMSTUDIO_QEMU")
    return [Path(given)] if given else [beside]


def find_programs() -> Programs:
    for folder in _folders():
        found = Programs(
            folder / f"qemu-system-x86_64{SUFFIX}",
            folder / f"qemu-img{SUFFIX}",
            folder / "share" / "edk2-x86_64-code.fd",
            folder / "share" / "edk2-x86_64-secure-vars.fd",
            folder / "share" / "edk2-x86_64-secure-vars.json",
        )
        if found.qemu.is_file() and found.qemu_img.is_file():
            return found
    raise Unsupported("qemu.missing", "QEMU is not installed: install KVM Studio again")


def version_of(qemu: Path) -> str:
    """The version of QEMU, "11.2.0"."""
    said = subprocess.run(  # noqa: S603
        [str(qemu), "--version"],
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
        creationflags=NO_WINDOW,
    ).stdout
    found = re.search(r"version (\d+\.\d+\.\d+)", said)
    if found is None:
        raise Unsupported("qemu.missing", f"{qemu} does not say its version")
    return found.group(1)
