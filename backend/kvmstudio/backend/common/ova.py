"""Export of a powered off VM to an OVA file (F-86).

An OVA is a tar archive: the OVF descriptor first, the SHA-256 manifest, then
the disks as streamOptimized VMDK, the only disk format every importer reads.
It is written next to its destination under a temporary name and renamed once
complete, so an .ova file is always whole.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import re
import shutil
import tarfile
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...services.tasks import Task
from ..errors import Conflict, Denied, Failed
from . import ovf, qemu_img

CHUNK = 1024 * 1024
VMDK_OPTIONS = "subformat=streamOptimized,adapter_type=lsilogic,compat6"
# Beyond, the sizes no longer fit the plain tar header the OVF standard asks for.
USTAR_LIMIT = 8 * 1024**3
# Share of the work spent converting the disks; packing them is the rest.
CONVERTING = 0.85


@dataclass(slots=True)
class Source:
    path: Path
    format: str
    capacity: int


def file_stem(name: str) -> str:
    """The VM's name as a file name every system accepts."""
    return re.sub(r"[^A-Za-z0-9._]+", "-", name).strip("-.") or "vm"


def _sha256(path: Path, step: Callable[[int], None]) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(CHUNK):
            digest.update(chunk)
            step(len(chunk))
    return digest.hexdigest()


class _Reader:
    """A file read by tarfile, telling how far it went."""

    def __init__(self, file: io.BufferedReader, step: Callable[[int], None]) -> None:
        self._file, self._step = file, step

    def read(self, size: int = -1) -> bytes:
        data = self._file.read(size)
        self._step(len(data))
        return data


def write(
    task: Task,
    name: str,
    sources: list[Source],
    describe: Callable[[list[ovf.OvfDisk]], bytes],
    dest: Path,
) -> dict[str, Any]:
    stem = file_stem(name)
    total = sum(s.capacity for s in sources) or 1
    try:
        work = Path(tempfile.mkdtemp(prefix=f".{stem}-", dir=dest.parent))
    except OSError as exc:
        raise Denied("export.unwritable", f"{dest.parent}: {exc.strerror}") from exc
    try:
        task.leftovers.add_folder(work)
        files: list[Path] = []
        before = 0
        for i, source in enumerate(sources, 1):
            target = work / f"{stem}-disk{i}.vmdk"
            files.append(target)
            start, share = before / total, source.capacity / total

            def progress(
                part: float,
                start: float = start,
                share: float = share,
                size: int = source.capacity,
            ) -> None:
                task.measure("converting", int(part * size), size)
                task.report((start + part * share) * CONVERTING, dest.name)

            progress(0)
            qemu_img.convert_progress(
                source.path, source.format, target, "vmdk", progress, options=VMDK_OPTIONS
            )
            before += source.capacity

        # Every disk is read twice: for its digest, then into the archive.
        to_read = 2 * sum(f.stat().st_size for f in files) or 1
        done = 0

        def step(count: int) -> None:
            nonlocal done
            done += count
            task.report(CONVERTING + (1 - CONVERTING) * done / to_read)

        descriptor = describe(
            [
                ovf.OvfDisk(f.name, f.stat().st_size, s.capacity)
                for f, s in zip(files, sources, strict=True)
            ]
        )
        manifest = f"SHA256({stem}.ovf)= {hashlib.sha256(descriptor).hexdigest()}\n"
        manifest += "".join(f"SHA256({f.name})= {_sha256(f, step)}\n" for f in files)

        partial = work / "archive"
        big = any(f.stat().st_size >= USTAR_LIMIT for f in files)
        with tarfile.open(
            partial, "w", format=tarfile.GNU_FORMAT if big else tarfile.USTAR_FORMAT
        ) as tar:
            for member, data in ((f"{stem}.ovf", descriptor), (f"{stem}.mf", manifest.encode())):
                tar.addfile(_entry(member, len(data)), io.BytesIO(data))
            for file in files:
                with file.open("rb") as f:
                    tar.addfile(_entry(file.name, file.stat().st_size), _Reader(f, step))
                file.unlink()
        # link() refuses an existing name, where rename() would replace the file.
        try:
            os.link(partial, dest)
        except FileExistsError:
            raise Conflict("export.exists", f"{dest} already exists") from None
        except OSError:  # no hard links there (exFAT, some shares)
            if dest.exists():
                raise Conflict("export.exists", f"{dest} already exists") from None
            os.replace(partial, dest)
    except OSError as exc:
        raise Failed("export.failed", str(exc)) from exc
    except qemu_img.QemuImgError as exc:
        raise Failed("export.failed", str(exc)) from exc
    finally:
        with contextlib.suppress(OSError):
            shutil.rmtree(work)
    return {"path": str(dest)}


def _entry(name: str, size: int) -> tarfile.TarInfo:
    entry = tarfile.TarInfo(name)
    entry.size = size
    entry.mode = 0o644
    return entry
