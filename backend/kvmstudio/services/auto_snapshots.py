"""Snapshots taken at regular intervals (F-120).

The choice is kept with each VM: how often, and how many to keep. Only a
running VM is concerned, whose memory is written with its disks; one that is
off does not change. The oldest ones go as new ones come, but never one that
was given a name, and never one taken by hand. See services.scheduled for who
takes them.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, cast, get_args

from ..backend import Backend, BackendError
from ..backend.types import Snapshot, VmRecord
from ..errors import ApiException
from . import activity
from .tasks import Task, TaskRegistry
from .templates import is_template

KEY = "auto-snapshots"
Every = Literal["hour", "day", "week"]
PERIODS: dict[Every, int] = {"hour": 3600, "day": 86400, "week": 604800}
MAX_KEPT = 50
# How often it is checked whether one is due.
CHECK_S = 60
RETRY_S = 600
# Room that must stay on the disk once the memory is written.
MARGIN = 2 * 1024**3
_NAME = re.compile(r"^auto-\d{8}-\d{6}$")


@dataclass(frozen=True, slots=True)
class Schedule:
    every: Every
    keep: int


def schedule_of(metadata: dict[str, str]) -> Schedule | None:
    every, _, keep = metadata.get(KEY, "").partition(":")
    if every not in get_args(Every) or not keep.isdigit() or not 1 <= int(keep) <= MAX_KEPT:
        return None
    return Schedule(cast(Every, every), int(keep))


def set_schedule(backend: Backend, uuid: str, schedule: Schedule | None) -> None:
    if schedule is not None:
        if is_template(backend.vms.record(uuid).metadata):
            raise ApiException(409, "template.read_only", "A template never runs")
        if not backend.capabilities.snapshots_with_memory:
            raise ApiException(409, "snapshot.power_off_first", "Nothing keeps the memory here")
    value = f"{schedule.every}:{schedule.keep}" if schedule else ""
    backend.vms.set_metadata(uuid, **{KEY: value})


def automatic(snaps: list[Snapshot]) -> list[Snapshot]:
    """Those taken here and not named since, the oldest first."""
    ours = [s for s in snaps if _NAME.match(s.name) and not s.label]
    return sorted(ours, key=lambda s: (s.created, s.name))


def _due(snaps: list[Snapshot], schedule: Schedule, now: float) -> bool:
    # A named one counts too: it was taken at that time all the same.
    # Not one taken while the clock was ahead, which would hold back the next ones.
    last = max((s.created for s in snaps if _NAME.match(s.name) and s.created <= now), default=0)
    return now - last >= PERIODS[schedule.every]


@dataclass
class AutoSnapshots:
    backend: Backend
    tasks: TaskRegistry
    log: activity.Activity
    changed: Callable[[str], None]
    # Why the last one of a VM was not taken: said once, not every minute.
    refused: dict[str, str] = field(default_factory=dict)
    # After a failure, the next try waits: when each VM was last tried.
    tried: dict[str, float] = field(default_factory=dict)

    def run_due(self, now: float | None = None) -> str | None:
        """Start the one snapshot that is due, if any; the UUID of its VM.

        One at a time: writing the memory of several VMs at once would slow
        them all down.
        """
        now = time.time() if now is None else now
        if not self.backend.capabilities.snapshots_with_memory:
            return None
        if any(t.kind == "snapshot" for t in self.tasks.running()):
            return None
        for record in self.backend.vms.records():
            schedule = schedule_of(record.metadata)
            if schedule is None or record.summary.state != "running":
                continue
            if is_template(record.metadata):
                continue
            uuid = record.summary.uuid
            if uuid in self.tasks.busy() or 0 <= now - self.tried.get(uuid, 0) < RETRY_S:
                continue
            try:
                if not _due(self.backend.snapshots.all(uuid), schedule, now):
                    continue
                self._check(uuid, now)
            except BackendError as exc:
                self._refuse(record, exc)
                continue
            self.refused.pop(uuid, None)
            self.tried[uuid] = now
            self._start(record, schedule, now)
            return uuid
        return None

    def _check(self, uuid: str, now: float) -> None:
        self.backend.snapshots.check_new(uuid, _name(now), "", True)
        limits = self.backend.snapshots.limits(uuid)
        if limits.raw_disks or limits.raw_nvram:
            raise ApiException(409, "snapshot.raw_disk", "Only qcow2 images keep snapshots")
        if limits.free < limits.memory + MARGIN:
            raise ApiException(409, "snapshot.no_space", f"{limits.free} bytes free")

    def _refuse(self, record: VmRecord, error: BackendError) -> None:
        uuid = record.summary.uuid
        if self.refused.get(uuid) != error.code:
            self.refused[uuid] = error.code
            self._tell(record, "snapshot.auto", "", error)

    def _tell(self, record: VmRecord, kind: str, detail: str, error: BackendError | None) -> None:
        entry = activity.Entry(time.time(), kind, "auto", record.summary.name, detail)
        if error is not None:
            entry.error, entry.message = error.code, error.detail
        self.log.add(entry)

    def _start(self, record: VmRecord, schedule: Schedule, now: float) -> None:
        uuid, name = record.summary.uuid, _name(now)

        def work(task: Task) -> dict[str, Any]:
            task.result = {"vm": uuid}
            error: BackendError | None = ApiException(500, "task.failed", "")
            try:
                self.backend.snapshots.take(uuid, name, "", task)
                self._forget_old(record, schedule)
                error = None
            except BackendError as exc:
                error = exc
                raise
            finally:
                self._tell(record, "snapshot.auto", name, error)
                self.changed(uuid)
            return {"vm": uuid, "name": name}

        self.tasks.start("snapshot", work, record.summary.name, vm=record.summary.uuid)

    def _forget_old(self, record: VmRecord, schedule: Schedule) -> None:
        uuid = record.summary.uuid
        for old in automatic(self.backend.snapshots.all(uuid))[: -schedule.keep]:
            self.backend.snapshots.delete(uuid, old.name)


def _name(now: float) -> str:
    return datetime.fromtimestamp(now).strftime("auto-%Y%m%d-%H%M%S")
