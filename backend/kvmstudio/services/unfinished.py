"""What an operation has made so far, so that nothing stays behind if it is cut.

An operation removes what it made when it fails or is cancelled. It cannot do
so when KVM Studio is killed, or when the server it copies to stops answering.
Each one therefore keeps a small file with the folders it made here and the
files it sent there. The file is locked while the operation runs: one that is
found unlocked at the next start belongs to an operation that was cut.

A copy that can go on also keeps what was asked, and how far it is: nothing of
it is removed until the person takes it up again or gives it up. One that brings
the disks of a VM already made there starts again instead: what it made goes as
for the others, and only what was asked stays.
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
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any

from ..config import state_dir

if TYPE_CHECKING:
    from ..backend import Backend

# Only names KVM Studio gives are ever deleted on a server: a disk on its way, the
# folder of its pieces, a VM half made, by the identifier it was given, a snapshot
# taken for the time of a copy, or SSH that was turned on for it.
_SENT = re.compile(
    r"^(?:[A-Za-z0-9_.-]+:import/kvmstudio-[0-9a-f]{12}-[a-z0-9]+\.(?:qcow2|raw)"
    r"|vm:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
    r"|dir:\[[^\[\]/\\]+\] kvmstudio-[0-9a-f]{12}"
    r"|snapshot:\d+:kvmstudio-move-[0-9a-f]{6}"
    r"|service:TSM-SSH)$"
)
_LOCK_AT = 1 << 30


def lock_file(file: IO[str]) -> bool:
    """False when someone else, of this process or another, holds it."""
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


@dataclass(frozen=True, slots=True)
class Asked:
    """The request a copy answers, to make it again. It never holds a password."""

    kind: str
    path: str
    body: dict[str, Any]
    # What is copied, as a person names it.
    target: str
    since: float


@dataclass(slots=True)
class Leftovers:
    """What one running operation would leave behind."""

    id: str
    folders: list[Path] = field(default_factory=list)
    sent: list[Sent] = field(default_factory=list)
    # Only for a copy that can go on: what was asked, and what is done of it.
    asked: Asked | None = None
    done: dict[str, Any] = field(default_factory=dict)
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

    def can_go_on(self, asked: Asked) -> None:
        with self._guard:
            self.asked = asked
            self._write()

    def mark(self, **done: Any) -> None:
        """Notes how far the copy is; what it speaks of must be on the disk already."""
        with self._guard:
            self.done.update(done)
            self._write(flushed=False)

    def from_the_start(self) -> None:
        """This copy is undone when it is cut; taken up, it is made again."""
        with self._guard:
            self.done["again"] = True
            self._write()

    def half_made(self, half: bool) -> None:
        """Whether the VM of the folder noted is still without all it should have."""
        with self._guard:
            self.done["half_made"] = half
            self._write()

    def start_over(self) -> None:
        """What was copied is no longer worth anything."""
        with self._guard:
            for path in self.folders:
                shutil.rmtree(path, ignore_errors=True)
            self.folders, self.done = [], {}
            self._write()

    def last_step(self) -> None:
        """From here the copy ends or is undone: it cannot be cut and go on."""
        with self._guard:
            self.asked = None
            self._write()

    def leave(self) -> None:
        """The copy stops here, to be taken up later."""
        with self._guard:
            self._shut()

    def close(self) -> None:
        """The operation is over: only what could not be removed there is kept."""
        with self._guard:
            self.folders, self.asked, self.done = [], None, {}
            if self._file is None:
                return
            if self.sent:
                self._write()
            self._shut()
            if not self.sent:
                with contextlib.suppress(OSError):
                    self.path.unlink()

    def _shut(self) -> None:
        file, self._file = self._file, None
        if file is not None:
            # On a full disk, closing tries again to write what could not be.
            with contextlib.suppress(OSError):
                file.close()

    def _write(self, *, flushed: bool = True) -> None:
        """flushed: a power cut must not lose it; how far a copy is may be a little late."""
        # Not being able to write this file must not stop the operation.
        with contextlib.suppress(OSError):
            if self._file is None:
                folder().mkdir(parents=True, exist_ok=True, mode=0o700)
                fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
                self._file = os.fdopen(fd, "r+", encoding="utf-8")
                lock_file(self._file)
            # In this order, being killed here loses nothing: what follows is not read.
            self._file.seek(0)
            self._file.write(self.as_json())
            self._file.flush()
            self._file.truncate()
            if flushed:
                os.fsync(self._file.fileno())

    def as_json(self) -> str:
        return json.dumps(
            {
                "folders": [str(f) for f in self.folders],
                "sent": [[s.host, s.port, s.node, s.volume] for s in self.sent],
                "asked": asdict(self.asked) if self.asked else None,
                "done": self.done,
            }
        )


def _read(file: IO[str], operation: str) -> Leftovers | None:
    try:
        data: dict[str, Any] = json.JSONDecoder().raw_decode(file.read())[0]
        return Leftovers(
            operation,
            [Path(f) for f in data["folders"]],
            [Sent(str(h), int(p), str(n), str(v)) for h, p, n, v in data["sent"]],
            Asked(**data["asked"]) if data.get("asked") else None,
            dict(data.get("done") or {}),
        )
    except (ValueError, KeyError, TypeError):
        return None


def can_go_on() -> list[Leftovers]:
    """The copies that were cut and can be taken up again, oldest first."""
    found = []
    for path in _files():
        with contextlib.suppress(OSError), path.open("r+", encoding="utf-8") as file:
            if lock_file(file):
                read = _read(file, path.stem)
                if read is not None and read.asked is not None:
                    found.append(read)
    return sorted(found, key=lambda cut: cut.asked.since if cut.asked else 0)


def take_up(operation: str) -> Leftovers | None:
    """This copy, now ours; None when it is over, or running."""
    for path in _files():
        if path.stem != operation:
            continue
        with contextlib.suppress(OSError):
            file = path.open("r+", encoding="utf-8")
            if lock_file(file):
                read = _read(file, path.stem)
                if read is not None and read.asked is not None:
                    read._file = file
                    return read
            file.close()
    return None


def _files() -> list[Path]:
    try:
        return sorted(folder().glob("*.json"))
    except OSError:
        return []


def _each(change: Callable[[Leftovers], None]) -> None:
    """Apply change to every operation that was cut, and forget those left with nothing.

    One that can go on from where it was is left as it is.
    """
    for path in _files():
        with contextlib.suppress(OSError):
            with path.open("r+", encoding="utf-8") as file:
                if not lock_file(file):
                    continue
                found = _read(file, path.stem)
                if found is not None and found.asked and not found.done.get("again"):
                    continue
                if found is not None:
                    change(found)
                    file.seek(0)
                    file.truncate()
                    file.write(found.as_json())
            if found is None or not (found.folders or found.sent or found.asked):
                path.unlink(missing_ok=True)


def clean_here(backend: Backend) -> list[Path]:
    """Remove the folders of the operations that were cut; those removed.

    A folder that a VM uses is kept, once the operation had finished its VM.
    """
    removed: list[Path] = []

    def clean(cut: Leftovers) -> None:
        vms = backend.vms.files()
        for path in list(cut.folders):
            if path.is_dir() and not path.is_symlink():
                using = [
                    vm
                    for vm in vms
                    if any(d.path and Path(d.path).is_relative_to(path) for d in vm.disks)
                ]
                # Started or renamed since, it is the person's.
                if cut.done.get("half_made") and all(
                    vm.name == path.name and not vm.active for vm in using
                ):
                    for vm in using:
                        backend.vms.undefine(vm.uuid, delete_nvram=True)
                    using = []
                if not using:
                    backend.vms.stop_copies(path)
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
