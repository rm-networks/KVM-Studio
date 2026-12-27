"""The guest tools CD, made by KVM Studio (F-64).

It lives in <location>/KVM-Studio/Tools, KVM Studio's own folder, never in a
user ISO library. The Windows installer comes from the virtio-win ISO of the
Preferences, which is only read.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Literal

from ...config import Config
from ...errors import ApiException
from ...paths import LIBRARY_DIRNAME, in_iso_library, resolve
from ..errors import BackendError
from ..types import WINDOWS_INSTALLER, VirtioState

TOOLS_DIRNAME = "Tools"
VOLUME_ID = "KS_TOOLS"
# The contents of the CDs, kept with the application (kvmstudio/guesttools/files).
FILES = Path(__file__).resolve().parents[2] / "guesttools" / "files"
# Shown in the dialog with a Copy button: the CD is found where the desktop
# mounted it, or mounted, with sudo on a server without udisks; install.sh
# asks for elevation itself.
LINUX_COMMAND = (
    "t='findmnt -nro TARGET -S LABEL=KS_TOOLS'; d=$($t) || { "
    "udisksctl mount -b /dev/disk/by-label/KS_TOOLS >/dev/null 2>&1 || { "
    "sudo mkdir -p /run/ks-tools && sudo mount -o ro LABEL=KS_TOOLS /run/ks-tools; }; "
    'd=$($t); }; sh "$d/install.sh"'
)


def tools_dir(config: Config) -> Path:
    location = config.storage.vm_default_location
    if location is None:
        raise ApiException(409, "library.no_root", "Choose a VM folder in Preferences first")
    return location / LIBRARY_DIRNAME / TOOLS_DIRNAME


def virtio_iso(config: Config) -> tuple[VirtioState, Path | None]:
    """State of the virtio-win ISO of the Preferences, and its path (resolved when ok)."""
    configured = config.defaults.virtio_win_iso
    if configured is None:
        return "unset", None
    path = resolve(str(configured))
    if not path.is_file():
        return "missing", configured
    if not in_iso_library(path, config):
        return "outside", configured
    return "ok", path


def checked_virtio_iso(config: Config) -> Path:
    state, path = virtio_iso(config)
    if state == "unset":
        raise ApiException(409, "guest.no_virtio_iso", "Set the virtio-win ISO in Preferences")
    if state == "missing":
        raise ApiException(404, "guest.virtio_missing", f"{path} does not exist")
    if state == "outside" or path is None:
        raise ApiException(403, "guest.virtio_outside", f"{path} is not in an ISO library")
    return path


if sys.platform == "win32":
    from .cd_image import extract, write_cd
else:

    def extract(iso: Path, name: str, dest: Path) -> None:
        """Copy a file of the top folder of an ISO image."""
        _xorriso(["-osirrox", "on", "-indev", str(iso), "-extract", f"/{name}", str(dest)])

    def write_cd(content: Path, label: str, dest: Path) -> None:
        # Rock Ridge (-r: owned by root, readable by all) keeps install.sh executable;
        # Joliet gives Windows its long names.
        _xorriso(["-as", "mkisofs", "-quiet", "-V", label, "-J", "-r",
                  "-o", str(dest), str(content)])  # fmt: skip


def _xorriso(args: list[str]) -> None:
    try:
        subprocess.run(  # noqa: S603
            ["xorriso", *args],  # noqa: S607
            check=True,
            capture_output=True,
            timeout=300,
        )
    except FileNotFoundError:
        raise ApiException(500, "guest.no_xorriso", "xorriso is not installed") from None
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.decode(errors="replace").strip()
        raise ApiException(500, "guest.iso_failed", detail) from None


def extract_installer(virtio: Path, dest: Path) -> None:
    """Copy the guest tools installer out of the virtio-win ISO, which is only read."""
    try:
        extract(virtio, WINDOWS_INSTALLER, dest)
    except BackendError as exc:
        if exc.code != "guest.iso_failed":
            raise
        raise ApiException(
            422, "guest.no_installer", f"{WINDOWS_INSTALLER} is not in {virtio}: {exc.detail}"
        ) from None
    dest.chmod(0o644)


def build_iso(family: Literal["windows", "linux"], dest: Path, virtio: Path | None = None) -> Path:
    """Write the guest tools CD for this family (rebuilt each time)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="kvmstudio-tools-") as tmp:
        content = Path(tmp) / "cd"
        shutil.copytree(FILES / family, content)
        if family == "linux":
            (content / "install.sh").chmod(0o755)
        if virtio is not None:
            extract_installer(virtio, content / WINDOWS_INSTALLER)
        partial = dest.with_suffix(".iso.part")
        try:
            write_cd(content, VOLUME_ID, partial)
        except BackendError:
            partial.unlink(missing_ok=True)
            raise
        partial.chmod(0o644)
        partial.replace(dest)
    return dest
