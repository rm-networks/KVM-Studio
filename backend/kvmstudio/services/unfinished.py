"""What an operation has made so far, so that nothing stays behind if it is cut.

An operation removes what it made when it fails or is cancelled. It cannot do
so when KVM Studio is killed, or when the server it copies to stops answering.
Each one therefore keeps a small file with the folders it made here and the
files it sent there. The file is locked while the operation runs: one that is
found unlocked at the next start belongs to an operation that was cut.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any

from ..config import state_dir

if TYPE_CHECKING:
    from ..backend import Backend

# Only names KVM Studio gives are ever deleted on a server: a disk on its way, the
# folder of its pieces, or a VM half made, by the identifier it was given.
_SENT = re.compile(
    r"^(?:[A-Za-z0-9_.-]+:import/kvmstudio-[0-9a-f]{12}-[a-z0-9]+\.(?:qcow2|raw)"
    r"|vm:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
    r"|dir:\[[^\[\]/\\]+\] kvmstudio-[0-9a-f]{12})$"
)
_LOCK_AT = 1 << 30


def _lock(file: IO[str]) -> bool:
    """False when a running operation, of this process or another, holds it."""
    try:
        if sys.platform == "win32":
            import msvcrt

            file.seek(_LOCK_AT)
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            file.seek(0)
        else:
            import fcntl

            fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def folder() -> Path:
    return state_dir() / "unfinished"


@dataclass(frozen=True, slots=True)
class Sent:
    """A file waiting on a server for the VM that will be made of it, or that VM."""

    host: str
    port: int
    node: str
    volume: str


@dataclass(slots=True)
class Leftovers:
    """What one running operation would leave behind."""

    id: str
    folders: list[Path] = field(default_factory=list)
    sent: list[Sent] = field(default_factory=list)
    _file: IO[str] | None = None
    _guard: threading.Lock = field(default_factory=threading.Lock)

    @property
    def path(self) -> Path:
        return folder() / f"{self.id}.json"

    def add_folder(self, path: Path) -> None:
        with self._guard:
            self.folders.append(path)
            self._write()

    def add_sent(self, sent: Sent) -> None:
        with self._guard:
            self.sent.append(sent)
            self._write()

    def removed(self, volume: str) -> None:
        with self._guard:
            self.sent = [s for s in self.sent if s.volume != volume]
            self._write()

    def close(self) -> None:
        """The operation is over: only what could not be removed there is kept."""
        with self._guard:
            self.folders = []
            if self._file is None:
                return
            if self.sent:
                self._write()
            self._file.close()
            self._file = None
            if not self.sent:
                self.path.unlink(missing_ok=True)

    def _write(self) -> None:
        # Not being able to write this file must not stop the operation.
        with contextlib.suppress(OSError):
            if self._file is None:
                folder().mkdir(parents=True, exist_ok=True, mode=0o700)
                fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
                self._file = os.fdopen(fd, "r+", encoding="utf-8")
                _lock(self._file)
            self._file.seek(0)
            self._file.truncate()
            self._file.write(self.as_json())
            self._file.flush()

    def as_json(self) -> str:
        return json.dumps(
            {
                "folders": [str(f) for f in self.folders],
                "sent": [[s.host, s.port, s.node, s.volume] for s in self.sent],
            }
        )


def _read(file: IO[str], operation: str) -> Leftovers | None:
    try:
        data: dict[str, Any] = json.load(file)
        return Leftovers(
            operation,
            [Path(f) for f in data["folders"]],
            [Sent(str(h), int(p), str(n), str(v)) for h, p, n, v in data["sent"]],
        )
    except (ValueError, KeyError, TypeError):
        return None


def _each(change: Callable[[Leftovers], None]) -> None:
    """Apply change to every operation that was cut, and forget those left with nothing."""
    try:
        paths = sorted(folder().glob("*.json"))
    except OSError:
        return
    for path in paths:
        with contextlib.suppress(OSError):
            with path.open("r+", encoding="utf-8") as file:
                if not _lock(file):
                    continue
                found = _read(file, path.stem)
                if found is not None:
                    change(found)
                    file.seek(0)
                    file.truncate()
                    file.write(found.as_json())
            if found is None or not (found.folders or found.sent):
                path.unlink(missing_ok=True)


def clean_here(backend: Backend) -> list[Path]:
    """Remove the folders of the operations that were cut; those removed.

    A folder that a VM uses is kept: the operation had made its VM already.
    """
    removed: list[Path] = []
    used: list[Path] | None = None

    def clean(cut: Leftovers) -> None:
        nonlocal used
        if used is None:
            used = [Path(d.path) for vm in backend.vms.files() for d in vm.disks if d.path]
        for path in list(cut.folders):
            if path.is_dir() and not path.is_symlink():
                if any(disk.is_relative_to(path) for disk in used):
                    pass  # the VM was made: its folder is no leftover
                else:
                    shutil.rmtree(path)
                    removed.append(path)
            cut.folders.remove(path)

    _each(clean)
    return removed


def clean_there(host: str, port: int, delete: Callable[[str, str], None]) -> list[str]:
    """Remove the files left on this server; delete takes a node and a volume."""
    removed: list[str] = []

    def clean(cut: Leftovers) -> None:
        for sent in list(cut.sent):
            if (sent.host, sent.port) != (host, port):
                continue
            if _SENT.match(sent.volume):
                delete(sent.node, sent.volume)
                removed.append(sent.volume)
            cut.sent.remove(sent)

    _each(clean)
    return removed
