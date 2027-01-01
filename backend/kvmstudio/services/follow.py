"""Moves a VM while it runs, or with its snapshots, between places of any kind.

A copy (services.copies) carries files, one state of a VM that is off. Here the
new VM is made first with empty disks, and its content is brought in passes:

- each snapshot from the oldest, taken again there once its content is there;
- when the VM runs, its disks as they are, then again what changed meanwhile;
- then the VM is asked to shut down, the last changes follow, and it starts there.

The digest of each block brought is kept, so that a pass only sends the blocks
that differ, whatever the kind of storage on either side. What a running VM was
writing during a pass may be read half written: the last pass, once it is off,
puts it right. The source stays where it is, powered off.
"""

from __future__ import annotations

import contextlib
import errno
import logging
import queue
import re
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Generic, Protocol, TypeVar

from ..errors import ApiException
from . import nbd
from .patience import RESTART_S, UNREACHABLE, Patience
from .tasks import Task

log = logging.getLogger(__name__)

SNAPSHOTS_LEFT = "snapshots_left"
MEMORY_LEFT = "snapshot_memory_left"
NOT_STARTED = "not_started"
# Added to the text of such a snapshot, wherever it goes: what starts the VM again
# when it is gone back to, and what other tools show of it.
RAN = "Taken while the virtual machine was running; its memory was not copied."
# Shown on the new VM until everything is there.
UNFINISHED = "This copy is not finished."

# Another pass while the VM runs, as long as there is this much left to bring.
_ENOUGH = 256 * nbd.BLOCK
_AHEAD = 8
# Blocks written between two flushes: what is kept in memory to be written again.
_KEPT = 64
_POLL_S = 2.0
_ASK_AGAIN_S = 60.0


class Disk(Protocol):
    """What is asked of a disk that is written: services.nbd.Disk, or another way to one."""

    size: int

    def write(self, at: int, data: bytes) -> None: ...

    def clear(self, at: int, count: int) -> None: ...

    def flush(self) -> None: ...

    def close(self) -> None: ...


class Readable(Protocol):
    size: int

    def read(self, at: int, count: int) -> bytes: ...

    def blocks(self) -> Iterable[tuple[int, bool]]: ...

    def close(self) -> None: ...


Connect = Callable[[], Readable]
Writer = Callable[[], Disk]
Digests = Iterator[tuple[int, str]]
T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class State:
    # What its server knows it by.
    key: str
    name: str
    description: str = ""
    # Taken while the VM ran: it starts again when it is gone back to.
    memory: bool = False

    @property
    def text(self) -> str:
        """Its description there, where the memory does not come."""
        return noted(self.description, self.memory)


def noted(text: str, ran: bool) -> str:
    return f"{text}\n{RAN}".strip() if ran else text


def read_note(description: str) -> tuple[str, bool]:
    """The text of a snapshot, and whether it left its memory behind."""
    text = description.rstrip()
    return (text.removesuffix(RAN).rstrip(), True) if text.endswith(RAN) else (description, False)


@dataclass(frozen=True, slots=True)
class Layer:
    """A disk to read: all of it, or only the parts (place, length) that differ from before."""

    connect: Connect
    parts: list[tuple[int, int]] | None = None


@dataclass(slots=True)
class Feed:
    """What reads the disks of a VM where it is."""

    # Snapshots the VM comes from, the oldest first; those of other branches stay.
    states: list[State]
    left: int
    running: bool
    # Number of the disk and key of the snapshot, "" for now -> what to read, in order.
    read: Callable[[int, str, Task], AbstractContextManager[list[Layer]]]
    state: Callable[[], str]
    shut_down: Callable[[], None]
    start: Callable[[], None]
    # The digests worked out where the disk is, when that spares sending it.
    digests: Callable[[int, str], Digests] | None = None
    # Addresses of the network cards.
    macs: list[str] = field(default_factory=list)
    # How many times it is read while it runs, at most.
    passes: int = 4
    # Undoes what reading it took.
    release: Callable[[], None] = lambda: None
    # Where to put what does not go straight from one place to the other.
    work: Path = field(default_factory=Path)


class Place(Protocol):
    """The new VM, off and with empty disks."""

    def write(self, disk: int) -> AbstractContextManager[Writer]: ...

    def snapshot(self, state: State, task: Task) -> None: ...

    def finish(self) -> None: ...

    def start(self) -> None: ...


def lineage(
    rows: Iterable[tuple[State, str | None]], current: str | None
) -> tuple[list[State], int]:
    """The snapshots that lead to the current one, and how many do not.

    rows: each one and the key of its parent.
    """
    known = {state.key: (parent, state) for state, parent in rows}
    line: list[State] = []
    while current in known:
        parent, state = known[current]
        line.insert(0, state)
        if parent in {s.key for s in line}:
            break
        current = parent
    return line, len(known) - len(line)


def fitting(name: str, pattern: re.Pattern[str], taken: set[str], longest: int) -> str:
    """The closest name a place takes for a snapshot."""
    if not pattern.fullmatch(name):
        name = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-")
        name = name if name[:1].isalpha() else f"s-{name}"
    name = name[:longest].rstrip("-")
    first, number = name if len(name) > 1 else f"{name}-1", 2
    name = first
    while name in taken or name == "current":
        name = f"{first[: longest - 4]}-{number}"
        number += 1
    taken.add(name)
    return name


class _Closes(Protocol):
    def close(self) -> None: ...


D = TypeVar("D", bound=_Closes)


class _Steady(Generic[D]):
    """A disk reached through a connection that may break, and come back."""

    def __init__(self, connect: Callable[[], D], task: Task, patience: float | None) -> None:
        self._connect = connect
        self._disk: D | None = None
        self._patience = Patience(task, patience)

    def run(self, work: Callable[[D], T]) -> T:
        while True:
            try:
                if self._disk is None:
                    self._disk = self._connect()
                done = work(self._disk)
                self._patience.went_on()
                return done
            except (ConnectionError, TimeoutError, nbd.Lost, FileNotFoundError) as exc:
                self.drop()
                # No file: the connection that carries the disk was not made again.
                said = "the connection ended" if isinstance(exc, FileNotFoundError) else str(exc)
                self._patience.wait(ApiException(503, UNREACHABLE, said))
            except OSError as exc:
                if exc.errno in (errno.ENOSPC, errno.EDQUOT):
                    raise ApiException(409, "copy.no_space", str(exc)) from exc
                raise ApiException(502, "copy.disk", str(exc)) from exc

    def drop(self) -> None:
        if self._disk is not None:
            self._disk.close()
            self._disk = None


class _Sent:
    """What is written to a disk, kept until the disk has it for good.

    A server whose power is cut loses what it had only in memory: once back, all that
    was not flushed is written again.
    """

    def __init__(self, dest: Writer, task: Task, patience: float | None) -> None:
        self._dest = dest
        self._kept: list[Callable[[Any], None]] = []
        self._disk = _Steady(self._connect, task, patience)
        self.size: int = self._disk.run(lambda d: d.size)

    def _connect(self) -> Any:
        disk = self._dest()
        try:
            for work in self._kept:
                work(disk)
        except BaseException:
            disk.close()
            raise
        return disk

    def run(self, work: Callable[[Any], None]) -> None:
        self._disk.run(work)
        self._kept.append(work)
        if len(self._kept) >= _KEPT:
            self.flush()

    def flush(self) -> None:
        self._disk.run(lambda d: d.flush())
        self._kept.clear()

    def drop(self) -> None:
        self._disk.drop()


def _ahead(items: Iterator[T]) -> Iterator[T]:
    """The same, read a little in advance by another thread."""
    waiting: queue.Queue[tuple[T | None, BaseException | None]] = queue.Queue(_AHEAD)
    over = threading.Event()

    def put(found: tuple[T | None, BaseException | None]) -> None:
        while not over.is_set():
            try:
                waiting.put(found, timeout=0.5)
                return
            except queue.Full:
                continue

    def work() -> None:
        try:
            for found in items:
                put((found, None))
                if over.is_set():
                    return
            put((None, None))
        except BaseException as exc:
            put((None, exc))

    thread = threading.Thread(target=work, name="disk-reader", daemon=True)
    thread.start()
    try:
        while True:
            found, failure = waiting.get()
            if failure is not None:
                raise failure
            if found is None:
                return
            yield found
    finally:
        over.set()
        thread.join(timeout=30)


def bring(
    task: Task,
    source: Layer,
    dest: Writer,
    known: dict[int, str],
    there: Digests | None,
    tell: Callable[[int, int], None],
    patience: float | None = None,
) -> int:
    """Make dest what source is; known: the digests of what dest holds, kept up to date.

    there: the digests of the source, when it can work them out. Returns the bytes written.
    """
    reads, writes = _Steady(source.connect, task, patience), _Sent(dest, task, patience)
    size = reads.run(lambda d: d.size)
    if writes.size < size:
        raise ApiException(502, "copy.disk", "the new disk is smaller than the one copied")

    def parts() -> Iterator[tuple[int, bytes]]:
        for start, length in source.parts or ():
            for at in range(start, start + length, nbd.BLOCK):
                count = min(nbd.BLOCK, start + length - at)
                yield at, reads.run(lambda d, at=at, n=count: d.read(at, n))  # type: ignore[misc]

    def rows() -> Iterator[tuple[int, str | None]]:
        """Each block and its digest, None for one to read."""
        last = -1
        try:
            for last, found in there or ():
                yield last, found
            if there is not None:
                return
        except ApiException as exc:
            # A slow disk or a cut connection: the rest is read from here, which can wait.
            log.warning("digests of a disk stopped at block %d: %s", last, exc.detail)
        for number, some in reads.run(lambda d: list(d.blocks())):
            if number > last:
                yield number, None if some else ""

    def changes() -> Iterator[tuple[int, bytes | None]]:
        """Each block and its content, None when it is the same."""
        for number, found in rows():
            if found == known.get(number, ""):
                yield number, None
                continue
            at = number * nbd.BLOCK
            count = min(nbd.BLOCK, size - at)
            data = b"" if found == "" else reads.run(lambda d, at=at, n=count: d.read(at, n))  # type: ignore[misc]
            now = nbd.digest(data)
            if now == known.get(number, ""):
                yield number, None
            else:
                yield number, data if now else b""

    written = 0
    try:
        if source.parts is not None:
            total = sum(length for _, length in source.parts)
            for at, part in _ahead(parts()):
                writes.run(lambda d, at=at, part=part: d.write(at, part))  # type: ignore[misc]
                written += len(part)
                tell(written, total)
                # Neither what it was, nor empty.
                for number in range(at // nbd.BLOCK, (at + len(part) - 1) // nbd.BLOCK + 1):
                    known[number] = "?"
            writes.flush()
            return written
        for number, data in _ahead(changes()):
            at = number * nbd.BLOCK
            count = min(nbd.BLOCK, size - at)
            tell(at + count, size)
            if data is None:
                continue
            if data:
                writes.run(lambda d, at=at, data=data: d.write(at, data))  # type: ignore[misc]
                known[number] = nbd.digest(data)
            else:
                writes.run(lambda d, at=at, n=count: d.clear(at, n))  # type: ignore[misc]
                known.pop(number, None)
            written += count
        writes.flush()
    finally:
        reads.drop()
        writes.drop()
    return written


def _wait_off(task: Task, feed: Feed) -> None:
    """Asked to shut down, a VM takes its time: the person may power it off meanwhile."""
    task.enter("stopping")
    asked = 0.0
    while feed.state() != "shutoff":
        if time.monotonic() - asked > _ASK_AGAIN_S or not asked:
            asked = time.monotonic()
            # One that cannot be asked is left to the person.
            with contextlib.suppress(ApiException):
                feed.shut_down()
        task.report(task.progress)
        task.cancel.wait(_POLL_S)


def follow(task: Task, name: str, feed: Feed, disks: int, place: Place, work: Path) -> list[str]:
    """Bring everything there; what the person is to be told of.

    work: a folder for what cannot go straight there. Emptied by the caller.
    """
    feed.work = work
    try:
        return _follow(task, name, feed, disks, place)
    finally:
        with contextlib.suppress(ApiException):
            feed.release()


def _follow(task: Task, name: str, feed: Feed, disks: int, place: Place) -> list[str]:
    told = []
    if feed.left:
        told.append(SNAPSHOTS_LEFT)
    if any(state.memory for state in feed.states):
        told.append(MEMORY_LEFT)
    known: list[dict[int, str]] = [{} for _ in range(disks)]
    steps = (len(feed.states) + 1 + feed.running) * disks
    step = 0

    def one_pass(snapshot: str, patience: float | None = RESTART_S) -> int:
        nonlocal step
        written = 0
        for i in range(disks):

            def tell(done: int, size: int, step: int = step) -> None:
                task.measure("copying", done, size)
                part = min(step + done / size, steps - 0.01) / steps
                task.report(max(task.progress, 0.97 * part), name)

            # From the first pass: many storages do not say which blocks are empty.
            there = feed.digests(i, snapshot) if feed.digests else None
            with feed.read(i, snapshot, task) as layers, place.write(i) as dest:
                for layer in layers:
                    written += bring(task, layer, dest, known[i], there, tell, patience)
            step += 1
        return written

    for state in feed.states:
        one_pass(state.key)
        task.enter("snapshot")
        place.snapshot(state, task)
    if not feed.running:
        one_pass("")
        place.finish()
        return told
    for _ in range(feed.passes):
        if one_pass("") <= _ENOUGH:
            break
    try:
        _wait_off(task, feed)
        # The VM is off: it starts again soon if this does not go on.
        one_pass("", None)
        place.finish()
    except BaseException:
        # It was running before, and nothing else does its work.
        if feed.state() == "shutoff":
            feed.start()
        raise
    task.enter("starting")
    try:
        place.start()
    except Exception:
        told.append(NOT_STARTED)
    return told


def at(socket: Path | None) -> Callable[[], nbd.Disk]:
    if socket is None:  # a port of this computer: the ssh of Windows
        raise ApiException(409, "copy.not_here", "Only on Linux")
    return lambda: nbd.Disk(nbd.at_socket(str(socket)))


Job = Callable[[Task], dict[str, Any]]
