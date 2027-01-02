"""Long operations (copying disks) run in a thread the client follows and can cancel."""

from __future__ import annotations

import logging
import threading
import time
import uuid as uuidlib
from collections import deque
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from typing import Any, Literal

from ..backend import BackendError
from ..backend.common.causes import known_cause
from ..backend.errors import from_native
from ..errors import ApiException
from . import activity
from .patience import RESUMABLE
from .unfinished import Asked, Leftovers

log = logging.getLogger(__name__)

# What a copy is doing. "" when the operation has a single one.
Phase = Literal[
    "",
    "checking",
    "converting",
    "sending",
    "receiving",
    "creating",
    "copying",
    "installing",
    "snapshot",
    "stopping",
    "starting",
]
State = Literal["running", "done", "failed", "cancelled"]
# Finished tasks are kept a while for the client to read their outcome.
KEEP_FINISHED = 20
# The speed told is the one of the last seconds, not since the start.
SPEED_WINDOW_S = 8.0


class Cancelled(Exception):
    """Raised inside a task when the user cancelled it."""


@dataclass(slots=True)
class Task:
    id: str
    kind: str
    state: State = "running"
    progress: float = 0.0
    step: str = ""
    result: dict[str, Any] = field(default_factory=dict)
    error_code: str | None = None
    error_detail: str | None = None
    # What it acts on, as a person names it: a VM, a folder.
    target: str = ""
    # The VM of this computer it works on: shown as busy meanwhile.
    vm: str = ""
    cancel: threading.Event = field(default_factory=threading.Event)
    # A copy between two places, both named for the person following it.
    source: str = ""
    destination: str = ""
    phase: Phase = ""
    # Bytes of the current phase; None when they are not known.
    done_bytes: int | None = None
    total_bytes: int | None = None
    _leftovers: Leftovers | None = None
    _marks: deque[tuple[float, int]] = field(default_factory=deque)

    def report(self, progress: float, step: str | None = None) -> None:
        """Called by the work itself; stops it when the user cancelled."""
        if self.cancel.is_set():
            raise Cancelled
        self.progress = max(0.0, min(1.0, progress))
        if step is not None:
            self.step = step

    def measure(self, phase: Phase, done: int, total: int | None = None) -> None:
        """How many bytes of this phase are done, from which the speed is worked out."""
        now = time.monotonic()
        marks = self._marks
        if phase != self.phase or total != self.total_bytes or (marks and done < marks[-1][1]):
            marks.clear()
        self.phase, self.done_bytes, self.total_bytes = phase, done, total
        # A few marks a second are enough, whatever the size of the blocks.
        if len(marks) > 1 and now - marks[-2][0] < 0.25:
            marks[-1] = (now, done)
        else:
            marks.append((now, done))
        while len(marks) > 2 and now - marks[0][0] > SPEED_WINDOW_S:
            marks.popleft()

    def enter(self, phase: Phase, done: int | None = None, total: int | None = None) -> None:
        """A phase whose size is not known, or told too seldom for a speed."""
        self.phase, self.done_bytes, self.total_bytes = phase, done, total
        self._marks.clear()

    @property
    def leftovers(self) -> Leftovers:
        """Where to note what is made on the way, removed at next start if this is cut."""
        if self._leftovers is None:
            self._leftovers = Leftovers(self.id)
        return self._leftovers

    def goes_on(self, exc: BaseException) -> bool:
        """Whether what is made stays, for the copy to be taken up again."""
        return (
            self.leftovers.asked is not None
            and isinstance(exc, BackendError)
            and exc.code in RESUMABLE
        )

    @property
    def speed(self) -> int | None:
        """Bytes a second over the last seconds; None until it means something."""
        marks = list(self._marks)
        if self.done_bytes is None or len(marks) < 2:
            return None
        # A copy that stalls slows down in what is told, instead of keeping its last speed.
        elapsed = time.monotonic() - marks[0][0]
        return int((marks[-1][1] - marks[0][1]) / elapsed) if elapsed >= 1 else None

    @property
    def seconds_left(self) -> int | None:
        """For the current phase alone: the next ones have a speed of their own."""
        speed = self.speed
        if not speed or self.total_bytes is None or self.done_bytes is None:
            return None
        return max(0, round((self.total_bytes - self.done_bytes) / speed))


Work = Callable[[Task], dict[str, Any]]


def _clash(kind: str, other: str) -> bool:
    """Two copies of a VM go together; nothing goes with a snapshot, nor a backup with another."""
    return "snapshot" in (kind, other) or kind == other == "backup"


def _busy(task: Task) -> ApiException:
    return ApiException(409, "vm.busy", f"{task.target or task.vm}: {task.kind}")


class TaskRegistry:
    def __init__(
        self,
        log: activity.Activity | None = None,
        on_busy: Callable[[], None] = lambda: None,
    ) -> None:
        """on_busy hears that a VM is taken by a task, or free again."""
        self._log = log
        self._on_busy = on_busy
        self._tasks: dict[str, Task] = {}
        self._lock = threading.Lock()

    def start(
        self,
        kind: str,
        work: Work,
        target: str = "",
        *,
        asked: Asked | None = None,
        cut: Leftovers | None = None,
        vm: str = "",
    ) -> Task:
        """asked: a copy that can go on once cut; cut: the one it takes up."""
        task = Task(id=str(uuidlib.uuid4()), kind=kind, target=target, vm=vm)
        with self._lock:
            for other in self._tasks.values():
                if vm and other.vm == vm and other.state == "running" and _clash(kind, other.kind):
                    raise _busy(other)
            finished = [t for t in self._tasks.values() if t.state != "running"]
            for old in finished[:-KEEP_FINISHED]:
                del self._tasks[old.id]
            self._tasks[task.id] = task

        entry = activity.defer()
        if entry is not None and not target:
            task.target = entry.target

        if cut is not None:
            task._leftovers = cut
        if asked is not None:
            task.leftovers.can_go_on(asked)

        def run() -> None:
            left = False
            state: State = "failed"
            try:
                task.result = work(task)
                task.progress = 1.0
                state = "done"
            except Cancelled:
                state = "cancelled"
            except Exception as exc:
                known = from_native(exc)
                if known is not None:
                    task.error_code, task.error_detail = known.code, known.detail
                    left = task.goes_on(known)
                else:  # reported to the client as is
                    log.error("task %s", kind, exc_info=exc)
                    task.error_code = known_cause(str(exc)) or "task.failed"
                    task.error_detail = str(exc)
            try:
                if left:
                    task.leftovers.leave()
                else:
                    task.leftovers.close()
            finally:
                # Told last: who reads it may take the copy up at once.
                task.state = state
            task._marks.clear()  # no speed once it is over
            if vm:
                self._on_busy()
            if entry is not None and self._log is not None:
                entry.error = "task.cancelled" if state == "cancelled" else task.error_code
                entry.message = task.error_detail or ""
                self._log.add(entry)

        threading.Thread(target=run, name=f"task-{kind}", daemon=True).start()
        if vm:
            self._on_busy()
        return task

    def check_free(self, vms: Collection[str]) -> None:
        """Before a VM is deleted, moved or put back: nothing may be reading its files."""
        for task in self.running():
            if task.vm in vms:
                raise _busy(task)

    def busy(self) -> dict[str, str]:
        """The VMs a task works on, with the kind of that task."""
        return {t.vm: t.kind for t in self.running() if t.vm}

    def running(self) -> list[Task]:
        with self._lock:
            return [t for t in self._tasks.values() if t.state == "running"]

    def get(self, task_id: str) -> Task:
        task = self._tasks.get(task_id)
        if task is None:
            raise ApiException(404, "task.not_found", f"no task {task_id}")
        return task
