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

import queue
import re
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, TypeVar

from ..errors import ApiException
from . import nbd
from .patience import UNREACHABLE, Patience
from .tasks import Task

SNAPSHOTS_LEFT = "snapshots_left"
MEMORY_LEFT = "snapshot_memory_left"
NOT_STARTED = "not_started"
# Shown on the new VM until everything is there.
UNFINISHED = "This copy is not finished."

# Another pass while the VM runs, as long as there is this much left to bring.
_ENOUGH = 256 * nbd.BLOCK
_PASSES = 4
_AHEAD = 8
_POLL_S = 2.0
_ASK_AGAIN_S = 60.0

Connect = Callable[[], nbd.Disk]
Digests = Iterator[tuple[int, str]]
T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class State:
    name: str
    description: str = ""
    memory: bool = False


@dataclass(slots=True)
class Feed:
    """What reads the disks of a VM where it is."""

    # Snapshots the VM comes from, the oldest first; those of other branches stay.
    states: list[State]
    left: int
    running: bool
    # Number of the disk and snapshot, "" for now -> the disk.
    read: Callable[[int, str], AbstractContextManager[Connect]]
    state: Callable[[], str]
    shut_down: Callable[[], None]
    start: Callable[[], None]
    # The digests worked out where the disk is, when that spares sending it.
    digests: Callable[[int, str], Digests] | None = None
    # Addresses of the network cards.
    macs: list[str] = field(default_factory=list)


class Place(Protocol):
    """The new VM, off and with empty disks."""

    def write(self, disk: int) -> AbstractContextManager[Connect]: ...

    def snapshot(self, state: State, task: Task) -> None: ...

    def finish(self) -> None: ...

    def start(self) -> None: ...


def lineage(
    rows: Iterable[tuple[str, str | None, str, bool]], current: str | None
) -> tuple[list[State], int]:
    """The snapshots that lead to the current one, and how many do not.

    rows: name, parent, description, whether it holds the memory.
    """
    known = {name: (parent, State(name, text, memory)) for name, parent, text, memory in rows}
    line: list[State] = []
    while current in known:
        parent, state = known[current]
        line.insert(0, state)
        if parent in {s.name for s in line}:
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


class _Steady:
    """A disk served through a connection that may break, and come back."""

    def __init__(self, connect: Connect, task: Task) -> None:
        self._connect, self._task = connect, task
        self._disk: nbd.Disk | None = None
        self._patience = Patience(task)

    def run(self, work: Callable[[nbd.Disk], T]) -> T:
        while True:
            try:
                if self._disk is None:
                    self._disk = self._connect()
                done = work(self._disk)
                self._patience.went_on()
                return done
            except (ConnectionError, TimeoutError, nbd.Lost, FileNotFoundError) as exc:
                self.drop()
                self._patience.wait(ApiException(503, UNREACHABLE, str(exc)))
            except OSError as exc:
                raise ApiException(502, "copy.disk", str(exc)) from exc

    def drop(self) -> None:
        if self._disk is not None:
            self._disk.close()
            self._disk = None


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
    source: Connect,
    dest: Connect,
    known: dict[int, str],
    there: Digests | None,
    tell: Callable[[int, int], None],
) -> int:
    """Make dest what source is; known: the digests of what dest holds, kept up to date.

    there: the digests of the source, when it can work them out. Returns the bytes written.
    """
    reads, writes = _Steady(source, task), _Steady(dest, task)
    size = reads.run(lambda d: d.size)
    if writes.run(lambda d: d.size) < size:
        raise ApiException(502, "copy.disk", "the new disk is smaller than the one copied")

    def changes() -> Iterator[tuple[int, bytes | None]]:
        """Each block and its content, None when it is the same."""
        rows: Iterator[tuple[int, str | None]]
        if there is not None:
            rows = iter(there)
        else:
            full = list(reads.run(lambda d: list(d.blocks())))
            rows = ((n, None if some else "") for n, some in full)
        for number, found in rows:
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
        writes.run(lambda d: d.flush())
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
            feed.shut_down()
        task.report(task.progress)
        task.cancel.wait(_POLL_S)


def follow(task: Task, name: str, feed: Feed, disks: int, place: Place) -> list[str]:
    """Bring everything there; what the person is to be told of."""
    told = []
    if feed.left:
        told.append(SNAPSHOTS_LEFT)
    if any(state.memory for state in feed.states):
        told.append(MEMORY_LEFT)
    known: list[dict[int, str]] = [{} for _ in range(disks)]
    steps = (len(feed.states) + 1 + feed.running) * disks
    step = 0

    def one_pass(snapshot: str) -> int:
        nonlocal step
        written = 0
        for i in range(disks):

            def tell(done: int, size: int, step: int = step) -> None:
                task.measure("copying", done, size)
                part = min(step + done / size, steps - 0.01) / steps
                task.report(max(task.progress, 0.97 * part), name)

            # From the first pass: many storages do not say which blocks are empty.
            there = feed.digests(i, snapshot) if feed.digests else None
            with feed.read(i, snapshot) as source, place.write(i) as dest:
                written += bring(task, source, dest, known[i], there, tell)
            step += 1
        return written

    for state in feed.states:
        one_pass(state.name)
        task.enter("snapshot")
        place.snapshot(state, task)
    if not feed.running:
        one_pass("")
        place.finish()
        return told
    for _ in range(_PASSES):
        if one_pass("") <= _ENOUGH:
            break
    try:
        _wait_off(task, feed)
        one_pass("")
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


def at(socket: Path | None) -> Connect:
    if socket is None:  # a port of this computer: the ssh of Windows
        raise ApiException(409, "copy.not_here", "Only on Linux")
    return lambda: nbd.Disk(nbd.at_socket(str(socket)))


Job = Callable[[Task], dict[str, Any]]
