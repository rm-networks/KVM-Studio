"""Disk images, through qemu-img: their format, their backing chain, copies."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..errors import Failed
from ..types import Appliance, ForeignDisk
from . import appliance, foreign, qemu_img

# A disk read over the network: how long QEMU waits for its connection to come back.
RECONNECT_S = 120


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
            raise Failed("storage.failed", str(exc)) from exc

    def copy_with_progress(
        self, src: Path, src_fmt: str, dest: Path, fmt: str, on_progress: Callable[[float], None]
    ) -> None:
        self._copy(src, src_fmt, dest, fmt, on_progress)

    def copy_from_socket(
        self, socket: Path, dest: Path, fmt: str, on_progress: Callable[[float], None]
    ) -> None:
        served = {
            "driver": "raw",
            "file": {
                "driver": "nbd",
                "server": {"type": "unix", "path": str(socket)},
                "reconnect-delay": RECONNECT_S,
            },
        }
        self._copy("json:" + json.dumps(served), None, dest, fmt, on_progress)

    def read_appliance(self, path: Path) -> Appliance:
        return appliance.read(path)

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
            raise Failed("storage.failed", str(exc)) from exc
