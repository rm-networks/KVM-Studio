"""Where KVM Studio may touch files, and the checks that keep it there.

Every path coming from a client is resolved (symlinks and "..") before being
compared to the allowed roots: the KVM Studio library root, and the declared
ISO libraries (read only). Anything else is refused with a 403.
"""

from __future__ import annotations

import sys
from pathlib import Path, PureWindowsPath

from .config import Config
from .errors import ApiException

LIBRARY_DIRNAME = "KVM-Studio"
VMS_DIRNAME = "VM"


class PathNotAllowed(ApiException):
    def __init__(self, path: str) -> None:
        super().__init__(403, "path.not_allowed", f"{path} is outside the allowed folders")


def library_root(config: Config) -> Path | None:
    """<chosen location>/KVM-Studio/VM, or None until a location is configured."""
    location = config.storage.vm_default_location
    if location is None:
        return None
    return location / LIBRARY_DIRNAME / VMS_DIRNAME


# Field of a VM's notes giving the library root its folder note was written
# under: once the VM location changes, a note from the former tree no longer
# says where a VM is.
LIBRARY_KEY = "library"


def noted_root(config: Config) -> str:
    """The library root a VM's folder note is written under."""
    root = library_root(config)
    return str(resolve(root)) if root is not None else ""


def location_of(chosen: Path) -> Path:
    """The location meant when a KVM-Studio tree is picked at its own level.

    Picking <location>/KVM-Studio or <location>/KVM-Studio/VM of an existing
    tree means <location>: without this, the library would be looked for in
    KVM-Studio/KVM-Studio/VM and the VMs already there would not show.
    """
    if chosen.name == VMS_DIRNAME and chosen.parent.name == LIBRARY_DIRNAME:
        return chosen.parent.parent
    if chosen.name == LIBRARY_DIRNAME and (chosen / VMS_DIRNAME).is_dir():
        return chosen.parent
    return chosen


def iso_roots(config: Config) -> list[Path]:
    return [lib.path for lib in config.iso_libraries]


def resolve(path: str | Path) -> Path:
    return Path(path).expanduser().resolve()


def rebased(path: str, old: Path, new: Path) -> str:
    """The same place under new/ for a path under old/; any other path as it is."""
    p = resolve(path)
    return str(new / p.relative_to(old)) if p.is_relative_to(old) else path


def _on_another_computer(path: str | Path, base: Path) -> bool:
    r"""True for \\server\share\... when the allowed folder is not on that share.

    Resolving such a path makes Windows sign in to the server it names: a path
    sent by a guest must be refused before that.
    """
    drive = PureWindowsPath(path).drive
    return drive.startswith("\\\\") and drive.casefold() != base.drive.casefold()


def is_within(path: str | Path, root: Path) -> bool:
    """True if path is root itself or below it, after resolving both."""
    base = resolve(root)
    if sys.platform == "win32" and _on_another_computer(path, base):
        return False
    return resolve(path).is_relative_to(base)


def is_strictly_within(path: str | Path, root: Path) -> bool:
    base = resolve(root)
    if sys.platform == "win32" and _on_another_computer(path, base):
        return False
    resolved = resolve(path)
    return resolved != base and resolved.is_relative_to(base)


def in_library(path: str | Path, config: Config) -> bool:
    root = library_root(config)
    return root is not None and is_strictly_within(path, root)


def in_iso_library(path: str | Path, config: Config) -> bool:
    return any(is_strictly_within(path, root) for root in iso_roots(config))


def confine(path: str, config: Config, *, allow_iso: bool = True) -> Path:
    """Return the resolved path if it is allowed, raise PathNotAllowed otherwise."""
    if in_library(path, config) or (allow_iso and in_iso_library(path, config)):
        return resolve(path)
    raise PathNotAllowed(path)
