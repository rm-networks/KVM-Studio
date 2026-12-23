"""Snapshots left in disk images that no VM knows.

They stay behind when a VM is forgotten and made again around its disks, or
when another tool takes a snapshot straight in the file. Nothing shows them,
and they keep room in the image.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterable
from pathlib import Path

from ..errors import Failed, NotFound
from ..types import LostSnapshot
from . import qemu_img


def memory_sizes(images: Iterable[Path]) -> dict[str, int]:
    """Bytes of memory kept with each snapshot, which is all in one of the images."""
    sizes: dict[str, int] = {}
    for path in images:
        for snap in qemu_img.snapshots(path):
            name = str(snap["name"])
            sizes[name] = sizes.get(name, 0) + int(snap.get("vm-state-size") or 0)
    return sizes


def find(images: Iterable[Path], known: set[str]) -> list[LostSnapshot]:
    found: dict[str, LostSnapshot] = {}
    for path in images:
        for snap in qemu_img.snapshots(path):
            name = str(snap["name"])
            if name in known:
                continue
            before = found.get(name)
            size, files = int(snap.get("vm-state-size") or 0), [str(path)]
            if before is not None:
                size, files = size + before.size, before.files + files
            found[name] = LostSnapshot(name, int(snap.get("date-sec") or 0), size, files)
    return sorted(found.values(), key=lambda s: (s.created, s.name))


def delete(lost: list[LostSnapshot], name: str) -> None:
    snap = next((s for s in lost if s.name == name), None)
    if snap is None:
        raise NotFound("snapshot.not_found", f"no snapshot {name}")
    try:
        for file in snap.files:
            qemu_img.snapshot(Path(file), "delete", name)
    except qemu_img.QemuImgError as exc:
        raise Failed("snapshot.failed", str(exc)) from exc


def free_beside(images: Iterable[Path]) -> int:
    """The least room left on the disks of this computer that hold these images."""
    rooms = []
    for path in images:
        try:
            rooms.append(shutil.disk_usage(path.parent).free)
        except OSError:
            continue
    return min(rooms, default=0)
