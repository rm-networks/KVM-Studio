"""Files copied between this computer and the system of a running VM.

The QEMU guest agent reads and writes them inside the guest, so nothing goes
over its network and nothing is shared for good. It works as the
administrator of the guest: a file sent belongs to it.
"""

from __future__ import annotations

import base64
import os
import re
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, Protocol

from ..errors import ApiException
from ..names import is_file_name
from .tasks import Task

# What one message to the agent may carry: it fails to read larger ones.
PIECE = 48 * 1024
BLOCK = 21 * PIECE
# Room left on the disk of this computer, whatever the guest pretends to send.
KEEP_FREE = 512 * 1024 * 1024
_WINDOWS_PATH = re.compile(r"^[A-Za-z]:[\\/]")

# A command of the agent and its arguments; its answer, or an error of the API.
Ask = Callable[[str, dict[str, Any]], Any]


class GuestFiles(Protocol):
    def exists(self, path: str) -> bool: ...

    def read(self, path: str) -> Iterator[bytes]: ...

    def write(self, path: str, blocks: Iterator[bytes]) -> None:
        """Replaces the file."""


def is_guest_path(path: str) -> bool:
    if any(ord(c) < 32 for c in path) or len(path) > 1024:
        return False
    return path.startswith("/") or bool(_WINDOWS_PATH.match(path))


def refusal(detail: str) -> ApiException:
    """What the agent said, turned into something to act on."""
    text = detail.lower()
    if "disabled" in text or "not allowed" in text or "has not been found" in text:
        return ApiException(409, "guest.files_disabled", detail)
    if any(s in text for s in ("no such file", "cannot find", "failed to open file")):
        return ApiException(404, "guest.no_file", detail)
    return ApiException(409, "guest.agent_refused", detail)


class AgentFiles:
    """Through the agent itself, for the VMs of this computer."""

    def __init__(self, ask: Ask) -> None:
        self._ask = ask

    def exists(self, path: str) -> bool:
        try:
            handle = self._ask("guest-file-open", {"path": path, "mode": "rb"})
        except ApiException as exc:
            if exc.code == "guest.no_file":
                return False
            raise
        self._ask("guest-file-close", {"handle": handle})
        return True

    def read(self, path: str) -> Iterator[bytes]:
        handle = self._ask("guest-file-open", {"path": path, "mode": "rb"})
        try:
            while True:
                answer = self._ask("guest-file-read", {"handle": handle, "count": BLOCK})
                if answer.get("count"):
                    yield base64.b64decode(answer["buf-b64"], validate=True)
                if answer.get("eof") or not answer.get("count"):
                    return
        finally:
            self._ask("guest-file-close", {"handle": handle})

    def write(self, path: str, blocks: Iterator[bytes]) -> None:
        handle = self._ask("guest-file-open", {"path": path, "mode": "wb"})
        try:
            for block in blocks:
                while block:
                    answer = self._ask(
                        "guest-file-write",
                        {"handle": handle, "buf-b64": base64.b64encode(block[:PIECE]).decode()},
                    )
                    if not answer["count"]:
                        raise ApiException(409, "guest.agent_refused", f"{path}: nothing written")
                    block = block[answer["count"] :]
            self._ask("guest-file-flush", {"handle": handle})
        finally:
            self._ask("guest-file-close", {"handle": handle})


def prepare_send(
    files: GuestFiles, source: Path, folder: str, *, replace: bool
) -> Callable[[Task], dict[str, Any]]:
    """Check a copy to the guest now; the returned job does it."""
    if not source.is_file():
        raise ApiException(404, "files.no_file", f"{source} is not a file")
    if not is_guest_path(folder):
        raise ApiException(422, "guest.bad_path", f"not a full path of the guest: {folder}")
    end = "" if folder.endswith(("/", "\\")) else "/" if folder.startswith("/") else "\\"
    path = f"{folder}{end}{source.name}"
    if not replace and files.exists(path):
        raise ApiException(409, "guest.file_exists", path)

    def job(task: Task) -> dict[str, Any]:
        with source.open("rb") as stream:
            size, done = os.fstat(stream.fileno()).st_size or 1, 0

            def blocks() -> Iterator[bytes]:
                nonlocal done
                while block := stream.read(BLOCK):
                    task.measure("sending", done, size)
                    task.report(done / size, source.name)
                    yield block
                    done += len(block)

            files.write(path, blocks())
        return {"path": path}

    return job


def _free_name(folder: Path, name: str) -> Path:
    stem, dot, suffix = name.partition(".") if not name.startswith(".") else (name, "", "")
    number, target = 1, folder / name
    while target.exists():
        number += 1
        target = folder / f"{stem} ({number}){dot}{suffix}"
    return target


def prepare_fetch(files: GuestFiles, path: str, folder: Path) -> Callable[[Task], dict[str, Any]]:
    """Check a copy from the guest now; the returned job does it."""
    if not is_guest_path(path):
        raise ApiException(422, "guest.bad_path", f"not a full path of the guest: {path}")
    if not folder.is_absolute() or not folder.is_dir():
        raise ApiException(404, "files.no_folder", f"{folder} is not a folder")
    # The guest chose this name, not the person: only a plain file name is taken.
    name = re.split(r"[\\/]" if _WINDOWS_PATH.match(path) else "/", path)[-1]
    if not is_file_name(name):
        raise ApiException(422, "guest.bad_path", f"not the name of a file: {path}")
    if not files.exists(path):
        raise ApiException(404, "guest.no_file", path)

    def job(task: Task) -> dict[str, Any]:
        part = folder / f".{name[:200]}.{task.id[:8]}.part"
        try:
            with part.open("xb") as stream:
                done = 0
                for block in files.read(path):
                    # The size is not known before the end: only the amount is told.
                    done += len(block)
                    task.measure("receiving", done)
                    task.report(task.progress, name)
                    if shutil.disk_usage(folder).free < KEEP_FREE + len(block):
                        raise ApiException(409, "files.disk_full", f"{folder} is almost full")
                    stream.write(block)
            target = _free_name(folder, name)
            part.rename(target)
        finally:
            part.unlink(missing_ok=True)
        return {"path": str(target)}

    return job
