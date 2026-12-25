"""Snapshots and backups made at regular times, with or without a window.

While KVM Studio is open it looks after them itself. Once it is closed, the
system starts `kvm-studio --scheduled` from time to time: it makes what is due,
then ends. One of the two at a time: whoever holds the lock has its turn.
"""

from __future__ import annotations

import contextlib
import json
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import IO, Any

from ..backend import Backend, BackendError
from ..config import Config, state_dir
from ..private_files import write_private
from . import auto_snapshots, backups, unfinished
from .activity import Activity, Entry
from .auto_snapshots import AutoSnapshots
from .backups import ScheduledBackups
from .tasks import TaskRegistry

POLL_S = 0.5


class Turn:
    """Held by the one who looks after what is scheduled."""

    def __init__(self) -> None:
        self._file: IO[str] | None = None

    def take(self) -> bool:
        """False while another one holds it."""
        if self._file is not None:
            return True
        path = state_dir() / "scheduled.lock"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            file = path.open("a+", encoding="utf-8")
        except OSError:
            return False
        if not unfinished.lock_file(file):
            file.close()
            return False
        self._file = file
        return True

    def release(self) -> None:
        if self._file is not None:
            self._file.close()
            self._file = None


# The one of this process, kept until it ends.
turn = Turn()


def _stop_file() -> Path:
    return state_dir() / "scheduled.stop"


def take_over(seconds: float = 60) -> None:
    """Has the turn before the VMs are looked for, on Windows.

    A VM answers to one program at a time there. What the other one was making
    is given up, and made again from here.
    """
    if turn.take():
        return
    end = time.monotonic() + seconds
    with contextlib.suppress(OSError):
        _stop_file().touch()
    while not turn.take() and time.monotonic() < end:
        time.sleep(POLL_S)
    with contextlib.suppress(OSError):
        _stop_file().unlink(missing_ok=True)


def is_wanted(backend: Backend) -> bool:
    """Whether a VM has something made at regular times."""
    return any(
        auto_snapshots.schedule_of(vm.metadata) is not None
        or backups.settings_of(vm.metadata).every is not None
        for vm in backend.vms.records()
    )


def arrange(backend: Backend) -> None:
    """Have the system start us when it is needed, and only then."""
    with contextlib.suppress(BackendError, OSError):
        backend.platform.work_when_closed(is_wanted(backend))


class Scheduler:
    def __init__(
        self,
        backend: Backend,
        config: Callable[[], Config],
        tasks: TaskRegistry,
        log: Activity,
        changed: Callable[[str], None],
    ) -> None:
        self._snapshots = AutoSnapshots(backend, tasks, log, changed)
        self._backups = ScheduledBackups(backend, config, tasks, log)
        self._known: dict[str, Any] = {}
        self._read()

    def start_due(self) -> list[tuple[str, str]]:
        """Starts what is due; the kind of each and its VM."""
        started = []
        for kind, run in (
            ("snapshot", self._snapshots.run_due),
            ("backup", self._backups.run_due),
        ):
            with contextlib.suppress(BackendError, OSError):
                if uuid := run():
                    started.append((kind, uuid))
        self._write()
        return started

    # What was refused is told once, and what failed waits, from one start to the next.

    def _memory(self) -> dict[str, Any]:
        return {
            "snapshots": self._snapshots.refused,
            "backups": self._backups.refused,
            "tried": self._backups.tried,
        }

    def _read(self) -> None:
        try:
            found = json.loads(self._path.read_text(encoding="utf-8"))
            for name, memory in self._memory().items():
                memory.update(found[name])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
        self._known = json.loads(json.dumps(self._memory()))

    def _write(self) -> None:
        now = self._memory()
        if now == self._known:
            return
        with contextlib.suppress(OSError):
            write_private(self._path, json.dumps(now).encode())
        self._known = json.loads(json.dumps(now))

    @property
    def _path(self) -> Path:
        return state_dir() / "scheduled.json"


def run(config: Config, open_backend: Callable[[Config], Backend]) -> int:
    """`kvm-studio --scheduled`: makes what is due now, then ends."""
    ours = turn
    if not ours.take():
        return 0  # KVM Studio is open, or already at it
    try:
        backend = open_backend(config)
    except BackendError as exc:
        print(exc.detail, file=sys.stderr)
        ours.release()
        return 1
    try:
        if not is_wanted(backend):
            backend.platform.work_when_closed(False)
            return 0
        log = Activity()
        for path in unfinished.clean_here(backend):
            log.add(Entry(time.time(), "cleanup", "auto", str(path)))
        return _make_all(backend, config, log)
    finally:
        backend.close()
        ours.release()


def _make_all(backend: Backend, config: Config, log: Activity) -> int:
    tasks = TaskRegistry(log)
    scheduler = Scheduler(backend, lambda: config, tasks, log, lambda _uuid: None)
    seen: set[tuple[str, str]] = set()
    while started := scheduler.start_due():
        while running := tasks.running():
            if _stop_file().exists():
                for task in running:
                    task.cancel.set()
            time.sleep(POLL_S)
        if _stop_file().exists() or not seen.isdisjoint(started):
            break  # one that fails is due again at once
        seen.update(started)
    return 0
