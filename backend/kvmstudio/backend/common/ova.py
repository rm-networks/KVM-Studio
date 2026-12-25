"""Export of a powered off VM to an OVA file, an OVF folder or disk images (F-86).

An OVA is a tar archive: the OVF descriptor first, the SHA-256 manifest, then
the disks as streamOptimized VMDK, the only disk format every importer reads.
An OVF folder holds the same files. Everything is written next to its destination
under a temporary name and renamed once complete, so an export is always whole.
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
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

from ...private_files import sync_file, sync_folder
from ...services.tasks import Task
from ..errors import Conflict, Denied, Failed
from ..types import ExportFormat, Keep, Kept
from . import ovf, qemu_img

CHUNK = 1024 * 1024
# Beyond, the sizes no longer fit the plain tar header the OVF standard asks for.
USTAR_LIMIT = 8 * 1024**3
# Share of the work spent converting the disks; packing them is the rest.
CONVERTING = 0.85
Describe = Callable[[list[ovf.OvfDisk], Kept | None], bytes]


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


def targets(dest: Path, fmt: ExportFormat, disks: int) -> list[Path]:
    """What an export makes: the archive, the folder of the OVF, or a file for each disk."""
    if fmt in ("ova", "ovf"):
        return [dest]
    more = [dest.with_name(f"{dest.stem}-{i}{dest.suffix}") for i in range(2, disks + 1)]
    return [dest, *more]


def check_free(dest: Path, fmt: ExportFormat, sources: list[Source]) -> None:
    if fmt not in ("ova", "ovf") and not sources:
        raise Conflict("export.no_disk", "The virtual machine has no disk")
    for path in targets(dest, fmt, len(sources)):
        if path.exists():
            raise Conflict("export.exists", f"{path} already exists")


# With less than this left, a file that could not be written is one the disk had no room for.
FULL = 4 * 1024**2


def write(
    task: Task,
    name: str,
    sources: list[Source],
    describe: Describe,
    dest: Path,
    fmt: ExportFormat = "ova",
    keep: Keep | None = None,
) -> dict[str, Any]:
    stem = file_stem(name)
    try:
        work = Path(tempfile.mkdtemp(prefix=f".{stem}-", dir=dest.parent))
    except OSError as exc:
        raise Denied("export.unwritable", f"{dest.parent}: {exc.strerror}") from exc
    try:
        task.leftovers.add_folder(work)
        if fmt == "ova":
            made = [_archive(task, work, stem, sources, describe, dest.name, keep)]
        elif fmt == "ovf":
            made = [_folder(task, work, stem, sources, describe, dest.name)]
        else:
            made = _disks(task, work, stem, sources, fmt, 1.0, dest.name)
        for path, wanted in zip(made, targets(dest, fmt, len(sources)), strict=True):
            _place(path, wanted)
    except (OSError, qemu_img.QemuImgError) as exc:
        # Seen before the unfinished files go; qemu-img does not always say it.
        if shutil.disk_usage(dest.parent).free < FULL:
            raise Conflict("export.no_space", f"{dest.parent}: {exc}") from exc
        raise Failed("export.failed", str(exc)) from exc
    finally:
        with contextlib.suppress(OSError):
            shutil.rmtree(work)
    return {"path": str(dest)}


def _disks(
    task: Task,
    work: Path,
    stem: str,
    sources: list[Source],
    fmt: Literal["stream", "qcow2", "vmdk", "vdi", "vhdx", "raw"],
    share: float,
    shown: str,
) -> list[Path]:
    """The disks in this format, for this share of the whole work."""
    total = sum(s.capacity for s in sources) or 1
    files: list[Path] = []
    before = 0
    for i, source in enumerate(sources, 1):
        target = work / f"{stem}-disk{i}.{'vmdk' if fmt == 'stream' else fmt}"
        files.append(target)

        def progress(part: float, before: int = before, size: int = source.capacity) -> None:
            task.measure("converting", int(part * size), size)
            task.report(share * (before + part * size) / total, shown)

        progress(0)
        if fmt == "stream":
            qemu_img.convert_to_stream(source.path, source.format, target, progress)
        else:
            qemu_img.convert_progress(source.path, source.format, target, fmt, progress)
        before += source.capacity
    return files


def _described(
    task: Task,
    work: Path,
    stem: str,
    sources: list[Source],
    describe: Describe,
    shown: str,
    reads: int,
    keep: Keep | None = None,
) -> tuple[bytes, bytes, list[Path], Callable[[int], None]]:
    """The descriptor, the manifest and the files, which are read this many times."""
    kept = keep(work) if keep else None
    if kept is not None:
        named = {k: f.rename(work / f"{stem}-{k}.bin") for k, f in kept.files.items()}
        kept = replace(kept, files=named)
    files = _disks(task, work, stem, sources, "stream", CONVERTING, shown)
    to_read = reads * sum(f.stat().st_size for f in files) or 1
    done = 0

    def step(count: int) -> None:
        nonlocal done
        done += count
        task.report(CONVERTING + (1 - CONVERTING) * done / to_read)

    descriptor = describe(
        [
            ovf.OvfDisk(f.name, f.stat().st_size, s.capacity)
            for f, s in zip(files, sources, strict=True)
        ],
        kept,
    )
    files = [*(kept.files.values() if kept else ()), *files]
    manifest = f"SHA256({stem}.ovf)= {hashlib.sha256(descriptor).hexdigest()}\n"
    manifest += "".join(f"SHA256({f.name})= {_sha256(f, step)}\n" for f in files)
    return descriptor, manifest.encode(), files, step


def _folder(
    task: Task,
    work: Path,
    stem: str,
    sources: list[Source],
    describe: Describe,
    shown: str,
) -> Path:
    descriptor, manifest, files, _step = _described(task, work, stem, sources, describe, shown, 1)
    folder = work / "folder"
    folder.mkdir()
    (folder / f"{stem}.ovf").write_bytes(descriptor)
    (folder / f"{stem}.mf").write_bytes(manifest)
    for file in files:
        file.rename(folder / file.name)
    return folder


def _archive(
    task: Task,
    work: Path,
    stem: str,
    sources: list[Source],
    describe: Describe,
    shown: str,
    keep: Keep | None,
) -> Path:
    # Every disk is read twice: for its digest, then into the archive.
    descriptor, manifest, files, step = _described(
        task, work, stem, sources, describe, shown, 2, keep
    )
    archive = work / "archive"
    if keep is not None:
        archive.touch(mode=0o600)  # the keys of the TPM are in it
    big = any(f.stat().st_size >= USTAR_LIMIT for f in files)
    with tarfile.open(
        archive, "w", format=tarfile.GNU_FORMAT if big else tarfile.USTAR_FORMAT
    ) as t:
        for member, data in ((f"{stem}.ovf", descriptor), (f"{stem}.mf", manifest)):
            t.addfile(_entry(member, len(data)), io.BytesIO(data))
        for file in files:
            with file.open("rb") as f:
                t.addfile(_entry(file.name, file.stat().st_size), _Reader(f, step))
            file.unlink()
    return archive


def _place(made: Path, dest: Path) -> None:
    """Give what was made its name, never in place of something else."""
    if made.is_dir():
        if dest.exists():
            raise Conflict("export.exists", f"{dest} already exists")
        for file in made.iterdir():
            sync_file(file)
        made.rename(dest)
        sync_folder(dest.parent)
        return
    # It has its name once it is on the disk: a power cut leaves no half file under it.
    sync_file(made)
    # link() refuses an existing name, where rename() would replace the file.
    try:
        os.link(made, dest)
    except FileExistsError:
        raise Conflict("export.exists", f"{dest} already exists") from None
    except OSError:  # no hard links there (exFAT, some shares)
        if dest.exists():
            raise Conflict("export.exists", f"{dest} already exists") from None
        os.replace(made, dest)
    sync_folder(dest.parent)


def _entry(name: str, size: int) -> tarfile.TarInfo:
    entry = tarfile.TarInfo(name)
    entry.size = size
    entry.mode = 0o644
    return entry
