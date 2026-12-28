"""Disk images, through qemu-img: their format, their backing chain, copies."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

from ..errors import BackendError, Failed
from ..types import Appliance, ForeignDisk, ServedDisk
from . import appliance, foreign, qemu_img, qemu_nbd
from .causes import known_cause

# A disk read over the network: how long QEMU waits for its connection to come back.
RECONNECT_S = 120


# A disk read over the network is written by this much: one that is cut goes on
# from the last of them.
SEGMENT = 512 * 1024**2


def _part_of(image: dict[str, Any], offset: int = 0, size: int | None = None) -> str:
    """What QEMU calls a part of an image."""
    part: dict[str, Any] = {"driver": "raw", "offset": offset, "file": image}
    if size is not None:
        part["size"] = size
    return "json:" + json.dumps(part)


def _served(disk: ServedDisk) -> tuple[dict[str, Any], tuple[str, ...]]:
    """Such a disk as QEMU names it, and the object that holds its key."""
    source: dict[str, Any] = {"driver": "nbd", "reconnect-delay": RECONNECT_S}
    if disk.socket is not None:
        return {**source, "server": {"type": "unix", "path": str(disk.socket)}}, ()
    server = {"type": "inet", "host": "127.0.0.1", "port": str(disk.port)}
    key = {
        "qom-type": "tls-creds-psk",
        "id": "key",
        "endpoint": "client",
        "username": disk.key_name,
        "dir": str(disk.keys),
    }
    return {**source, "server": server, "tls-creds": "key"}, (json.dumps(key),)


def _failure(exc: Exception) -> BackendError:
    """A full disk is told as such, not as a copy that failed."""
    return Failed(known_cause(str(exc)) or "storage.failed", str(exc))


def _to_disk(image: Path) -> None:
    with image.open("rb+") as file:
        os.fsync(file.fileno())


class Storage:
    def format_from_name(self, path: Path | str) -> str:
        """The format a file name stands for: qcow2 for .qcow2, raw for anything else."""
        return qemu_img.format_from_name(path)

    def backing_files(
        self, path: Path, fmt: str, stop: Callable[[Path], bool] | None = None
    ) -> list[str] | None:
        """Absolute paths of the backing chain below path, or None if unreadable."""
        return qemu_img.backing_files(path, fmt, stop)

    def image_info(self, path: Path, fmt: str) -> dict[str, Any] | None:
        return qemu_img.image_info(path, fmt)

    def rebase_unsafe(self, overlay: Path, backing: Path, backing_format: str | None) -> None:
        """Point overlay at backing without touching data (the backing file only moved)."""
        qemu_img.rebase_unsafe(overlay, backing, backing_format)

    def convert(self, src: Path, src_fmt: str, dest: Path, fmt: str) -> None:
        """A full copy of an image, sparse; fails with `Failed`."""
        try:
            qemu_img.convert(src, src_fmt, dest, fmt)
        except (qemu_img.QemuImgError, subprocess.SubprocessError, OSError) as exc:
            raise _failure(exc) from exc

    def create_sized(self, path: Path, size: int) -> None:
        try:
            qemu_img.create_sized(path, size)
        except (qemu_img.QemuImgError, OSError) as exc:
            raise _failure(exc) from exc

    def written_parts(self, path: Path, fmt: str) -> list[tuple[int, int]]:
        try:
            return qemu_img.written_parts(path, fmt)
        except (qemu_img.QemuImgError, OSError) as exc:
            raise _failure(exc) from exc

    def serve(
        self, path: Path, fmt: str, *, snapshot: str = "", write: bool = False
    ) -> AbstractContextManager[Path]:
        return qemu_nbd.served(path, fmt, snapshot=snapshot, write=write)

    def copy_with_progress(
        self, src: Path, src_fmt: str, dest: Path, fmt: str, on_progress: Callable[[float], None]
    ) -> None:
        self._copy(src, src_fmt, dest, fmt, on_progress)

    def copy_served(
        self,
        disk: ServedDisk,
        dest: Path,
        fmt: str,
        on_progress: Callable[[float], None],
        held: int,
        on_held: Callable[[int], None],
    ) -> None:
        served, secrets = _served(disk)
        made = {"driver": fmt, "file": {"driver": "file", "filename": str(dest)}}
        info = qemu_img.image_info(_part_of(served), None, objects=secrets)
        size = int(info["virtual-size"]) if info else 0
        if not size:
            raise Failed("storage.failed", f"{dest.name}: the disk served cannot be read")
        try:
            if not (held and dest.exists() and qemu_img.is_sound(dest, fmt)):
                held = 0
                dest.unlink(missing_ok=True)
                qemu_img.create_empty(dest, fmt, size)
            while held < size:
                count, start = min(SEGMENT, size - held), held

                def tell(part: float, start: int = start, count: int = count) -> None:
                    on_progress((start + part * count) / size)

                qemu_img.convert_progress(
                    _part_of(served, held, count),
                    None,
                    _part_of(made, held, count),
                    fmt,
                    tell,
                    into=True,
                    objects=secrets,
                )
                held += count
                _to_disk(dest)
                on_held(held)
        except (qemu_img.QemuImgError, OSError) as exc:
            raise _failure(exc) from exc

    def read_appliance(self, path: Path) -> Appliance:
        return appliance.read(path)

    def extract_foreign(self, file: ForeignDisk, dest: Path) -> None:
        appliance.extract(file, dest)

    def verify_foreign(
        self, disk: ForeignDisk, expected: tuple[str, str], on_read: Callable[[int], None]
    ) -> None:
        appliance.verify(disk, expected, on_read)

    def convert_foreign(
        self,
        disk: ForeignDisk,
        dest: Path,
        on_progress: Callable[[float], None],
        fmt: str = "qcow2",
    ) -> None:
        foreign.convert(disk, dest, on_progress, fmt)

    @staticmethod
    def _copy(
        src: Path | str,
        src_fmt: str | None,
        dest: Path,
        fmt: str,
        on_progress: Callable[[float], None],
    ) -> None:
        try:
            qemu_img.convert_progress(
                src, src_fmt, dest, fmt, on_progress, options=qemu_img.OPTIONS.get(fmt)
            )
        except (qemu_img.QemuImgError, OSError) as exc:
            raise _failure(exc) from exc
