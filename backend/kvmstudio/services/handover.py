"""VMs handed from one KVM Studio to another (F-123): the side that is asked.

A copy out: the VM is described, then each disk is written as one plain qcow2
file, read by the other side with its digest. A copy in: the disks come in
pieces, each at its place, so a connection that breaks goes on where it was;
they are compared with their digests, then checked as any disk made elsewhere
before QEMU opens one. The files wait in a folder of the library and go with
the handover, or by themselves when nobody asks for it any more.
"""

from __future__ import annotations

import hashlib
import secrets
import shutil
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import rules
from ..backend import Backend
from ..backend.types import ForeignDisk
from ..config import Config
from ..errors import ApiException
from ..paths import library_root, resolve
from . import copies
from .copies import Source, SourceDisk, Tell, Written
from .tasks import Task
from .unfinished import Leftovers

IDLE_S = 30 * 60.0
MAX_OPEN = 8
MAX_DISKS = 32
MAX_FIRMWARE = 64 * 1024 * 1024
BLOCK = 1024 * 1024
# Always left free by what is received.
KEEP_FREE = 1024**3
# What an image adds to its data: tables, at most a few thousandths of it.
SPARE = 64 * 1024 * 1024

Job = Callable[[Task], dict[str, Any]]


def digest_of(path: Path, on_read: Callable[[int], None]) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while block := file.read(BLOCK):
            digest.update(block)
            on_read(len(block))
    return digest.hexdigest()


@dataclass(slots=True)
class Handover:
    id: str
    folder: Path
    leftovers: Leftovers
    source: Source
    seen: float
    # Copies in only: makes the VM once everything is there.
    make: Job | None = None
    digests: list[str] = field(default_factory=list)
    # Busy: a job is reading or writing its files.
    jobs: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)

    def disk(self, number: int) -> Path:
        if not 0 <= number < len(self.source.disks):
            raise ApiException(404, "handover.not_found", f"disk {number}")
        return self.folder / f"{number}.qcow2"

    @property
    def firmware(self) -> Path:
        return self.folder / "firmware.raw"


def _only_the_library(backend: Backend, config: Config, uuid: str) -> None:
    """A guest reads what a clone would let them copy: disks of the library, bases included."""
    for disk in backend.vms.record(uuid).disks:
        if disk.device != "disk" or not disk.path:
            continue
        path = resolve(disk.path)
        rules.inside_library(path, config, f"{path} is outside the library")
        stop = rules.chain_stop(config, confined=True)
        chain = backend.storage.backing_files(path, disk.format, stop)
        if chain is None:
            raise ApiException(403, "clone.unreadable_disk", f"Cannot read {path}")
        rules.backing_chain(path, chain, config, confined=True)


class Handovers:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._open: dict[str, Handover] = {}
        self._lock = threading.Lock()
        self._clock = clock

    def _add(self, config: Config, source: Source) -> Handover:
        self.purge()
        root = library_root(config)
        parent = root if root is not None and root.is_dir() else Path(tempfile.gettempdir())
        with self._lock:
            if len(self._open) >= MAX_OPEN:
                raise ApiException(429, "handover.too_many", f"{MAX_OPEN} copies at once")
            id_ = secrets.token_hex(16)
            folder = Path(tempfile.mkdtemp(prefix=".handover-", dir=parent))
            leftovers = Leftovers(f"handover-{id_}")
            leftovers.add_folder(folder)
            found = Handover(id_, folder, leftovers, source, self._clock())
            self._open[id_] = found
        return found

    def get(self, id_: str) -> Handover:
        with self._lock:
            found = self._open.get(id_)
            if found is None:
                raise ApiException(404, "handover.not_found", "This copy is over")
            found.seen = self._clock()
            return found

    def close(self, id_: str) -> None:
        with self._lock:
            found = self._open.pop(id_, None)
        if found is not None:
            shutil.rmtree(found.folder, ignore_errors=True)
            found.leftovers.close()

    def purge(self) -> None:
        """Forget those nobody asked for in a while."""
        limit = self._clock() - IDLE_S
        with self._lock:
            old = [h.id for h in self._open.values() if h.seen < limit and not h.jobs]
        for id_ in old:
            self.close(id_)

    def close_all(self) -> None:
        for id_ in list(self._open):
            self.close(id_)

    def _busy(self, handover: Handover, job: Job) -> Job:
        def run(task: Task) -> dict[str, Any]:
            try:
                return job(task)
            finally:
                handover.jobs -= 1
                handover.seen = self._clock()

        handover.jobs += 1
        return run

    # Out

    def give(
        self, backend: Backend, config: Config, uuid: str, *, confined: bool = False
    ) -> Handover:
        if confined:
            _only_the_library(backend, config, uuid)
        return self._add(config, copies.from_computer(backend, uuid))

    def write_disk(self, handover: Handover, number: int) -> Job:
        """The job writes a disk to its file, and says its size and digest."""
        path, disk = handover.disk(number), handover.source.disks[number]

        def job(task: Task) -> dict[str, Any]:
            if not handover.lock.acquire(blocking=False):
                raise ApiException(409, "handover.busy", "This disk is being written")
            try:
                path.unlink(missing_ok=True)

                def on_write(part: float) -> None:
                    if shutil.disk_usage(handover.folder).free < KEEP_FREE:
                        raise ApiException(409, "handover.no_space", str(handover.folder.parent))
                    task.report(0.9 * part)

                try:
                    disk.write(task, path, "qcow2", on_write)
                except BaseException:
                    path.unlink(missing_ok=True)
                    raise
                size, done = path.stat().st_size, 0

                def on_read(count: int) -> None:
                    nonlocal done
                    done += count
                    task.measure("checking", done, size)
                    task.report(0.9 + 0.1 * done / size)

                return {"size": size, "sha256": digest_of(path, on_read)}
            finally:
                handover.lock.release()

        return self._busy(handover, job)

    # In

    def take(
        self,
        backend: Backend,
        config: Config,
        source: Source,
        *,
        name: str,
        folder: str,
        network: str | None,
    ) -> Handover:
        """Checks all that can be, before anything is sent."""
        if not 0 < len(source.disks) <= MAX_DISKS:
            raise ApiException(422, "pve.no_disk", f"{len(source.disks)} disks")
        handover = self._add(config, source)

        def received(number: int) -> Callable[[Task, Path, Written, Tell], None]:
            def write(task: Task, dest: Path, _written: Written, tell: Tell) -> None:
                path = handover.disk(number)
                disk = ForeignDisk(
                    path.name, path, "qcow2", path.stat().st_size, source.disks[number].size
                )
                done = 0

                def on_read(count: int) -> None:
                    nonlocal done
                    done += count
                    task.measure("checking", done, disk.size)
                    tell(0.3 * done / disk.size)

                backend.storage.verify_foreign(disk, ("sha256", handover.digests[number]), on_read)
                task.enter("converting")
                backend.storage.convert_foreign(disk, dest, lambda part: tell(0.3 + 0.7 * part))
                path.unlink()

            return write

        try:
            source.disks = [
                SourceDisk(d.bus, d.size, received(i)) for i, d in enumerate(source.disks)
            ]
            handover.make = copies.to_computer(
                source, backend, config, name=name, folder=folder, network=network
            )
        except BaseException:
            self.close(handover.id)
            raise
        return handover

    def receive(self, handover: Handover, number: int, offset: int, data: bytes) -> int:
        """Adds a piece at its place; the bytes held of this disk."""
        path = handover.disk(number)
        if handover.make is None or handover.digests:
            raise ApiException(409, "handover.busy", "Nothing is expected")
        with handover.lock:
            held = path.stat().st_size if path.exists() else 0
            if offset != held:
                raise ApiException(409, "handover.wrong_place", str(held))
            if held + len(data) > handover.source.disks[number].size * 1.01 + SPARE:
                raise ApiException(422, "handover.too_large", f"disk {number}")
            if shutil.disk_usage(handover.folder).free < len(data) + KEEP_FREE:
                raise ApiException(409, "handover.no_space", str(handover.folder.parent))
            with path.open("ab") as file:
                file.write(data)
            return held + len(data)

    def held(self, handover: Handover) -> list[int]:
        paths = [handover.disk(i) for i in range(len(handover.source.disks))]
        return [p.stat().st_size if p.exists() else 0 for p in paths]

    def finish(self, handover: Handover, digests: list[str]) -> Job:
        make = handover.make
        if make is None or handover.digests:
            raise ApiException(409, "handover.busy", "Nothing is expected")
        if len(digests) != len(handover.source.disks) or 0 in self.held(handover):
            raise ApiException(409, "handover.incomplete", "A disk is missing")
        handover.digests = digests

        def job(task: Task) -> dict[str, Any]:
            try:
                return make(task)
            finally:
                self.close(handover.id)

        return self._busy(handover, job)
