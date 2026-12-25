"""Disk files given to a VM: which ones are accepted, and moving them."""

from __future__ import annotations

import contextlib
import os
import shutil
from pathlib import Path

from ... import rules
from ...config import Config
from ...paths import in_iso_library, resolve
from ...private_files import sync_file
from ..errors import Conflict, Denied, Invalid, NotFound
from ..types import ExistingMode


def existing_disk(path: str, config: Config, mode: ExistingMode, *, confined: bool) -> Path:
    """The disk file an existing-disk VM starts from, checked for the chosen mode.

    The owner may pick a disk anywhere; a guest only inside the library. An ISO
    library is read only: a disk there can be copied, never used or moved.
    """
    if not os.path.isabs(path):
        raise Invalid("vm.disk_not_absolute", f"{path} is not an absolute path")
    source = resolve(path)
    in_iso = in_iso_library(source, config)
    rules.existing_disk(source, config, mode, confined=confined, shown=path)
    if in_iso and mode != "copy":
        raise Conflict(
            "vm.disk_in_iso_library", "ISO libraries are read only: copy the disk instead"
        )
    if not source.is_file():
        raise NotFound("vm.no_disk", f"{path} is not a file")
    if not os.access(source, os.R_OK):
        raise Denied("library.unreadable", f"{path} is not readable")
    return source


def move_file(src: Path, dest: Path) -> None:
    """rename(), or a copy then removal across file systems.

    The original only goes once the copy is on the disk; a copy that fails leaves nothing.
    """
    try:
        os.rename(src, dest)
    except OSError:
        try:
            shutil.copy2(src, dest)
            sync_file(dest)
        except OSError:
            with contextlib.suppress(OSError):
                dest.unlink()
            raise
        os.unlink(src)
