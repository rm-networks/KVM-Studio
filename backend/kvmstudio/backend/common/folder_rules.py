"""Which folders of the computer may be shared with a VM."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from ...config import Config
from ...paths import library_root
from ..errors import Denied, Invalid, NotFound

# What the guest gives to `mount`; the kernel keeps 36 bytes of it.
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,35}$")


def check_name(name: str) -> None:
    if not NAME_RE.match(name):
        raise Invalid("folder.bad_name", f"invalid name: {name}")


def check_folder(config: Config, path: str) -> tuple[Path, bool]:
    """The real folder, and whether it can only be read."""
    folder = Path(path)
    if not folder.is_absolute():
        raise Invalid("folder.not_absolute", f"{path} is not an absolute path")
    folder = folder.resolve()
    if not folder.is_dir():
        raise NotFound("folder.not_found", f"{folder} is not a folder")
    # On Windows the folder is served by KVM Studio itself, with the rights of the person.
    if sys.platform != "win32" and (folder.stat().st_uid != os.getuid() or os.getuid() == 0):
        raise Denied("folder.not_yours", f"{folder} belongs to another account")
    # Keys, passwords and settings are there: a folder inside is enough.
    if Path.home().resolve().is_relative_to(folder):
        raise Denied("folder.home", f"{folder} holds the whole home folder")
    root = library_root(config)
    if root is not None:
        library = root.resolve()
        # A guest would rewrite the disks of the others.
        if folder.is_relative_to(library) or library.is_relative_to(folder):
            raise Denied("folder.library", f"{folder} holds virtual machines")
    isos = [i.path.resolve() for i in config.iso_libraries]
    return folder, any(folder.is_relative_to(i) or i.is_relative_to(folder) for i in isos)
