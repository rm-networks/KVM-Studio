"""qemu-img, called with argument lists only (never through a shell).

The format of an image is always given with -f: it comes from the libvirt
definition, or from the file name, never from what the file contains. A raw
disk is written freely by its VM, which could put a qcow2 header there.
"""

from __future__ import annotations

import json
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

TIMEOUT = 30
# For a disk about to be used: a large copy that just ended keeps the storage busy.
PATIENT = 300
# A console program started by a window must not open a console on Windows.
NO_WINDOW: int = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MAX_CHAIN = 64
# "-p" prints "    (12.50/100%)" and rewrites it with carriage returns.
_PERCENT = re.compile(rb"\((\d+(?:\.\d+)?)/100%\)")

_STREAM = "subformat=streamOptimized,adapter_type=lsilogic,compat6"
# How a format is written when it is not QEMU's usual way. A VMDK in one file: an
# ESXi server does not put together a disk sent in several pieces.
OPTIONS = {"vmdk": "subformat=monolithicSparse,adapter_type=lsilogic"}
SECTOR = 512
# How often a conversion that says nothing looks whether it was cancelled.
_TICK_S = 0.5
# Place of the size of what precedes the data, in the header of a VMDK.
_OVERHEAD_AT = 64


class QemuImgError(Exception):
    pass


# Where it is when it is not in the PATH: beside the application, on Windows.
location: Path | None = None


def _qemu_img() -> str:
    exe = str(location) if location is not None else shutil.which("qemu-img")
    if exe is None:
        raise QemuImgError("qemu-img is not installed")
    return exe


def _with_us() -> list[str]:
    """What ends a program on Linux when KVM Studio ends, however that happens.

    A copy that went on alone would hold its file against the one that takes it up.
    """
    setpriv = shutil.which("setpriv") if sys.platform == "linux" else None
    return [setpriv, "--pdeathsig", "KILL", "--"] if setpriv else []


def format_from_name(path: Path | str) -> str:
    """The format a file name stands for: qcow2 for .qcow2, raw for anything else."""
    return "qcow2" if str(path).lower().endswith(".qcow2") else "raw"


def backing_chain(
    path: Path,
    fmt: str,
    stop: Callable[[Path], bool] | None = None,
    timeout: float = TIMEOUT,
) -> list[tuple[str, str]] | None:
    """The backing files below path and their formats, top first; None if unreadable.

    Only a qcow2 image has one: a raw image is never opened as anything else.
    Each level is opened on its own, with the format its parent records (raw
    when none), so nothing is opened before its name is known; the walk stops
    after the first path for which stop() is true.
    """
    chain: list[tuple[str, str]] = []
    current, current_fmt = path, fmt
    while current_fmt == "qcow2":
        info = image_info(current, "qcow2", timeout)
        if info is None:
            return None
        backing = info.get("full-backing-filename") or info.get("backing-filename")
        if not backing:
            break
        # Relative names are relative to the image that holds them.
        following = (current.parent / str(backing)).resolve()
        if str(following) in {name for name, _fmt in chain} or len(chain) >= MAX_CHAIN:
            return None
        current_fmt = str(info.get("backing-filename-format") or "raw")
        chain.append((str(following), current_fmt))
        if stop is not None and stop(following):
            break
        current = following
    return chain


def backing_files(
    path: Path,
    fmt: str,
    stop: Callable[[Path], bool] | None = None,
    timeout: float = TIMEOUT,
) -> list[str] | None:
    """Absolute paths of the backing chain below path, or None if unreadable."""
    chain = backing_chain(path, fmt, stop, timeout)
    return None if chain is None else [name for name, _fmt in chain]


def _run(args: list[str], timeout: float = TIMEOUT) -> str:
    try:
        return subprocess.run(  # noqa: S603
            [_qemu_img(), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=True,
            creationflags=NO_WINDOW,
        ).stdout
    except subprocess.CalledProcessError as exc:
        raise QemuImgError(exc.stderr.strip() or str(exc)) from exc


def _as(fmt: str | None) -> list[str]:
    """The format of an image, unless its name is a description that says it."""
    return ["-f", fmt] if fmt else []


def _with(objects: tuple[str, ...]) -> list[str]:
    """What an image needs beside its name, such as the key of a served disk."""
    return [arg for described in objects for arg in ("--object", described)]


def image_info(
    path: Path | str,
    fmt: str | None,
    timeout: float = TIMEOUT,
    *,
    objects: tuple[str, ...] = (),
) -> dict[str, Any] | None:
    try:
        args = ["info", *_with(objects), "--output=json", "-U", *_as(fmt), str(path)]
        info = json.loads(_run(args, timeout))
    except (QemuImgError, subprocess.SubprocessError, OSError, ValueError):
        return None
    return info if isinstance(info, dict) else None


def rebase_unsafe(overlay: Path, backing: Path, backing_format: str | None) -> None:
    """Point overlay at backing without touching data (the backing file only moved)."""
    args = ["rebase", "-u", "-f", "qcow2", "-b", str(backing)]
    if backing_format:
        args += ["-F", backing_format]
    _run([*args, str(overlay)])


def convert(src: Path, src_fmt: str, dest: Path, fmt: str) -> None:
    """Copy a disk image, keeping it sparse (no time limit: disks can be large)."""
    try:
        subprocess.run(  # noqa: S603
            [_qemu_img(), "convert", "-p", "-f", src_fmt, "-O", fmt, str(src), str(dest)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
            creationflags=NO_WINDOW,
        )
    except subprocess.CalledProcessError as exc:
        raise QemuImgError(exc.stderr.strip() or str(exc)) from exc


def create(path: Path, fmt: str, size_gib: int, *, preallocate: bool) -> None:
    """New disk image; preallocation reserves the space now (falloc: fast, no zero fill)."""
    args = ["create", "-q", "-f", fmt]
    if preallocate:
        args += ["-o", "preallocation=falloc"]
    _run([*args, str(path), f"{size_gib}G"], timeout=600)


def create_sized(path: Path, size: int) -> None:
    """An empty qcow2 image of exactly this many bytes, to receive a copy."""
    _run(["create", "-q", "-f", "qcow2", str(path), str(size)])


def convert_progress(
    src: Path | str,
    src_fmt: str | None,
    dest: Path | str,
    fmt: str,
    on_progress: Callable[[float], None],
    *,
    options: str | None = None,
    into: bool = False,
    objects: tuple[str, ...] = (),
) -> None:
    """convert(), telling on_progress how far it went (0 to 1).

    on_progress may raise to stop the copy: qemu-img is then ended and the
    exception goes on; the partial file is the caller's to remove.
    into: dest is there already, and holds nothing where src has nothing.
    """
    args = [_qemu_img(), "convert", *_with(objects), "-p", *_as(src_fmt)]
    args += ["-n", "--target-is-zero"] if into else ["-O", fmt]
    if options:
        args += ["-o", options]
    args += [str(src), str(dest)]
    proc = subprocess.Popen(  # noqa: S603
        [*_with_us(), *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0,
        creationflags=NO_WINDOW,
    )
    if sys.platform == "win32":
        from ...winapi import end_with_us

        end_with_us(proc.pid)
    out = proc.stdout
    if out is None:  # never: stdout is a pipe
        raise QemuImgError("no output from qemu-img")
    # Read aside: a source that no longer answers must not hold a cancellation.
    said: queue.SimpleQueue[bytes] = queue.SimpleQueue()

    def listen() -> None:
        while chunk := out.read(64):
            said.put(chunk)
        said.put(b"")

    threading.Thread(target=listen, name="qemu-img", daemon=True).start()
    buffer, part = b"", 0.0
    try:
        while True:
            try:
                chunk = said.get(timeout=_TICK_S)
            except queue.Empty:
                on_progress(part)
                continue
            if not chunk:
                break
            buffer += chunk
            *lines, buffer = re.split(rb"[\r\n]", buffer)
            for line in lines:
                if match := _PERCENT.search(line):
                    part = float(match.group(1)) / 100
                    on_progress(part)
        proc.wait()
    except BaseException:
        proc.kill()
        proc.wait()
        raise
    if proc.returncode != 0:
        error = proc.stderr.read().decode(errors="replace").strip() if proc.stderr else ""
        raise QemuImgError(error or f"qemu-img convert ended with {proc.returncode}")


def convert_to_stream(
    src: Path | str, src_fmt: str | None, dest: Path, on_progress: Callable[[float], None]
) -> None:
    """A VMDK read from one end to the other, the only kind every importer takes.

    qemu-img leaves out the empty marker that ends the stream, or pads the file
    with many. ESXi reads past the end in the first case and refuses the disk,
    and only counts the first one in its checksum in the second.
    """
    convert_progress(src, src_fmt, dest, "vmdk", on_progress, options=_STREAM)
    with dest.open("r+b") as file:
        file.seek(_OVERHEAD_AT)
        first = int.from_bytes(file.read(8), "little") * SECTOR  # where the data starts
        end = max(first, file.seek(0, 2) // SECTOR * SECTOR)
        while end > first:
            file.seek(end - SECTOR)
            if any(file.read(SECTOR)):
                break
            end -= SECTOR
        file.truncate(end)
        file.seek(end)
        file.write(bytes(SECTOR))


def create_empty(path: Path, fmt: str, size: int) -> None:
    """An image of this many bytes, to be filled by convert_progress(into=True)."""
    options = ["-o", OPTIONS[fmt]] if fmt in OPTIONS else []
    _run(["create", "-q", "-f", fmt, *options, str(path), str(size)])


def written_parts(path: Path, fmt: str) -> list[tuple[int, int]]:
    """Where (start, length) this image itself holds something, zeroes included."""
    rows = json.loads(_run(["map", "--output=json", "-f", fmt, "--", str(path)]))
    parts: list[tuple[int, int]] = []
    for row in rows:
        if row["depth"] or not row.get("present", True):
            continue
        start, length = int(row["start"]), int(row["length"])
        if parts and sum(parts[-1]) == start:
            parts[-1] = (parts[-1][0], parts[-1][1] + length)
        else:
            parts.append((start, length))
    return parts


def is_sound(path: Path, fmt: str) -> bool:
    """Whether an image left by a copy that was cut can be written further."""
    try:
        done = subprocess.run(  # noqa: S603
            [_qemu_img(), "check", "-q", "-f", fmt, str(path)],
            capture_output=True,
            check=False,
            creationflags=NO_WINDOW,
        )
    except (QemuImgError, OSError):
        return False
    return done.returncode in (0, 3)  # 3: lost room, but nothing wrong in what it holds


def create_overlay(dest: Path, backing: Path, backing_format: str) -> None:
    """A new qcow2 image whose unchanged blocks are read from backing (linked clone)."""
    _run(["create", "-q", "-f", "qcow2", "-b", str(backing), "-F", backing_format, str(dest)])


def has_gpt(path: Path | str, fmt: str | None) -> bool:
    """True when the disk starts with a GPT partition table (an UEFI system)."""
    with tempfile.TemporaryDirectory(prefix="kvmstudio-") as tmp:
        out = Path(tmp) / "head.raw"
        try:
            _run(["dd", *_as(fmt), "-O", "raw", "bs=512", "count=2", f"if={path}", f"of={out}"])
            head = out.read_bytes()
        except (QemuImgError, subprocess.SubprocessError, OSError):
            return False
    return head[512:520] == b"EFI PART"


def resize(path: Path, fmt: str, size: int) -> None:
    """Grow the virtual disk; the guest's partitions are its own business."""
    _run(["resize", "-q", "-f", fmt, str(path), str(size)])


def snapshot(path: Path, action: Literal["create", "apply", "delete"], name: str) -> None:
    """An internal snapshot of a qcow2 image that no process has open."""
    flag = {"create": "-c", "apply": "-a", "delete": "-d"}[action]
    _run(["snapshot", "-q", flag, name, str(path)], timeout=600)


def snapshot_names(path: Path) -> set[str]:
    info = image_info(path, "qcow2") or {}
    return {str(s["name"]) for s in info.get("snapshots", [])}


def snapshots(path: Path) -> list[dict[str, Any]]:
    """The internal snapshots of a qcow2 image: name, vm-state-size, date-sec..."""
    found = (image_info(path, "qcow2") or {}).get("snapshots", [])
    return [s for s in found if isinstance(s, dict) and s.get("name")]
