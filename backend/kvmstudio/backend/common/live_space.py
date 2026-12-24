"""Where the disks of a running VM are copied to, next to them, for the time of a copy."""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from ...services.tasks import Task
from ..errors import Conflict
from . import qemu_img

# Left free on the disk of the VM, which is still writing on it.
KEEP_FREE = 2 * 1024**3


@contextmanager
def empty_images(disks: list[tuple[Path, int]], task: Task) -> Iterator[list[Path]]:
    """An empty image for each disk, given with its size; they go away at the end."""
    parent = disks[0][0].parent
    # Windows does not say how much of a sparse file is really used.
    needed = sum(
        s.st_blocks * 512 if hasattr(s, "st_blocks") else s.st_size
        for s in (os.stat(path) for path, _size in disks)
    )
    free = shutil.disk_usage(parent).free
    if free < needed + KEEP_FREE:
        raise Conflict("backup.no_space", f"{needed} bytes to copy, {free} bytes free")
    work = Path(tempfile.mkdtemp(prefix=".backup-", dir=parent))
    try:
        task.leftovers.add_folder(work)
        work.chmod(0o711)  # QEMU may run under another account
        made = [work / f"{i}.qcow2" for i, _disk in enumerate(disks)]
        for (_path, size), copy in zip(disks, made, strict=True):
            qemu_img.create_sized(copy, size)
        yield made
    finally:
        shutil.rmtree(work, ignore_errors=True)
