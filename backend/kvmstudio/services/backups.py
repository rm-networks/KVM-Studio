"""Backups of a VM: whole copies kept elsewhere, not snapshots (F-122).

A backup is an OVA file, which other software reads too, with a small note
beside it that says which VM it is of. It is made in a folder the person
chose, best on another disk, and restored as a new VM by the import. The
schedule is kept with the VM; the old scheduled backups go once a new one is
complete, never one made by hand.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, cast, get_args

from ..backend import Backend, BackendError
from ..backend.types import Kept, StateKind, VmRecord
from ..config import Config
from ..errors import ApiException
from ..paths import in_iso_library, resolve
from ..private_files import write_private
from . import activity
from .auto_snapshots import PERIODS
from .tasks import Task, TaskRegistry

KEY = "backup"
Every = Literal["day", "week"]
MAX_KEPT = 50
KIND = "backup"
_NAME = re.compile(r"^[A-Za-z0-9._-]+-\d{8}-\d{6}\.ova$")


@dataclass(frozen=True, slots=True)
class Settings:
    folder: str = ""
    # None: only when asked.
    every: Every | None = None
    keep: int = 5


@dataclass(frozen=True, slots=True)
class Backup:
    file: str
    created: float
    size: int
    # Made by the schedule: one of those that make room for the next.
    scheduled: bool
    # What it lacks: "firmware" (the UEFI variables), "tpm".
    missing: tuple[str, ...] = ()


def settings_of(metadata: dict[str, str]) -> Settings:
    try:
        found = json.loads(metadata.get(KEY) or "{}")
        every, keep = found.get("every"), int(found.get("keep", 5))
        folder = str(found.get("folder", ""))
    except (ValueError, TypeError, AttributeError):
        return Settings()
    kept = cast(Every, every) if every in get_args(Every) and folder else None
    return Settings(folder, kept, min(max(keep, 1), MAX_KEPT))


def check_folder(config: Config, folder: str) -> Path:
    if not os.path.isabs(folder):
        raise ApiException(422, "files.not_absolute", f"{folder} is not an absolute path")
    path = resolve(folder)
    if not path.is_dir():
        raise ApiException(404, "files.no_folder", f"{path} is not a folder")
    if in_iso_library(path / "x", config):
        raise ApiException(403, "export.iso_library", "ISO libraries are read only")
    if not os.access(path, os.W_OK | os.X_OK):
        raise ApiException(403, "export.unwritable", f"Cannot write in {path}")
    return path


def set_settings(backend: Backend, config: Config, uuid: str, settings: Settings) -> None:
    if settings.folder:
        check_folder(config, settings.folder)
    elif settings.every:
        raise ApiException(422, "backup.no_folder", "a schedule needs a folder")
    value = json.dumps(asdict(settings)) if settings.folder else ""
    backend.vms.set_metadata(uuid, **{KEY: value})


def _stem(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._]+", "-", name).strip("-.") or "vm"


def _note(file: Path) -> Path:
    return file.with_suffix(".json")


def _described(file: Path, uuid: str) -> Backup | None:
    """The backup of this file; None when it is not one of this VM."""
    try:
        note = json.loads(_note(file).read_text(encoding="utf-8"))
        if note["uuid"] != uuid:
            return None
        return Backup(
            str(file),
            float(note["created"]),
            file.stat().st_size,
            bool(note["scheduled"]),
            tuple(kind for kind in get_args(StateKind) if kind in note.get("missing", ())),
        )
    except (OSError, ValueError, KeyError, TypeError):
        return None


def backups(folder: str, uuid: str) -> list[Backup]:
    """Those of a VM in this folder, the latest first; a renamed VM keeps its own."""
    if not folder:
        return []
    found = []
    with contextlib.suppress(OSError):  # an external disk that is not plugged in
        for file in Path(folder).glob("*/*.ova"):
            if _NAME.match(file.name) and (backup := _described(file, uuid)):
                found.append(backup)
    return sorted(found, key=lambda b: -b.created)


def _forget_cut(folder: Path, uuid: str) -> None:
    """Removes the notes of the backups that were cut before their end."""
    for note in folder.glob("*.json"):
        file = note.with_suffix(".ova")
        with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
            if (
                _NAME.match(file.name)
                and not file.exists()
                and json.loads(note.read_text(encoding="utf-8"))["uuid"] == uuid
            ):
                note.unlink()


def one(backend: Backend, uuid: str, file: str) -> Path:
    """The file of a backup of this VM; nothing else is ever read or removed."""
    settings = settings_of(backend.vms.record(uuid).metadata)
    for backup in backups(settings.folder, uuid):
        if backup.file == file:
            return Path(file)
    raise ApiException(404, "backup.not_found", file)


def delete(backend: Backend, uuid: str, file: str) -> None:
    _delete(one(backend, uuid, file))


def _delete(path: Path) -> None:
    try:
        path.unlink()
        _note(path).unlink(missing_ok=True)
        with contextlib.suppress(OSError):  # not empty
            path.parent.rmdir()
    except OSError as exc:
        raise ApiException(409, "backup.not_deleted", str(exc)) from exc


def _kept(backend: Backend, uuid: str, folder: Path, missing: list[str]) -> Kept:
    options, hardware = backend.options.get(uuid), backend.hardware.get(uuid)
    files: dict[StateKind, Path] = {}
    readers: list[tuple[StateKind, Callable[[str, Path], bool | None]]] = [
        ("firmware", backend.vms.firmware_variables),
        ("tpm", backend.vms.tpm_state),
    ]
    for kind, read in readers:
        path = folder / f"state-{kind}"
        path.touch(mode=0o600)
        got = read(uuid, path)
        if got:
            files[kind] = path
        elif got is False:
            missing.append(kind)
    return Kept(
        profile=options.profile or "other",
        disk_bus=hardware.disks[0].bus if hardware.disks else "",
        tpm=options.tpm,
        nics=[(nic.model, nic.mac) for nic in hardware.nics],
        files=files,
        threads=hardware.threads,
    )


Job = Callable[[Task], dict[str, Any]]


def prepare(
    backend: Backend,
    config: Config,
    uuid: str,
    *,
    scheduled: bool = False,
    now: float | None = None,
) -> Job:
    """Check a backup now; the returned job makes it."""
    record = backend.vms.record(uuid)
    settings = settings_of(record.metadata)
    if not settings.folder:
        raise ApiException(409, "backup.no_folder", "choose a folder first")
    root = check_folder(config, settings.folder)
    created = time.time() if now is None else now
    name = record.summary.name
    folder = root / _stem(name)
    file = folder / f"{_stem(name)}-{datetime.fromtimestamp(created):%Y%m%d-%H%M%S}.ova"
    if file.exists():
        raise ApiException(409, "export.exists", f"{file} already exists")
    missing: list[str] = []

    def keep(work: Path) -> Kept:
        kept = _kept(backend, uuid, work, missing)
        # Before the archive has its name: cut in between, no backup is left without its note.
        note = {"uuid": uuid, "name": name, "created": created, "scheduled": scheduled,
                "missing": missing}  # fmt: skip
        write_private(_note(file), json.dumps(note, ensure_ascii=False).encode())
        return kept

    write = backend.creation.prepare_export(uuid, file, live=True, keep=keep)

    def job(task: Task) -> dict[str, Any]:
        task.source, task.destination = name, str(folder)
        folder.mkdir(exist_ok=True)
        _forget_cut(folder, uuid)
        try:
            write(task)
        except BaseException:
            with contextlib.suppress(OSError):
                _note(file).unlink(missing_ok=True)
                folder.rmdir()  # only if it is empty
            raise
        if scheduled:
            old = [b for b in backups(settings.folder, uuid) if b.scheduled][settings.keep :]
            for backup in old:
                _delete(Path(backup.file))
        return {"path": str(file), "vm": uuid}

    return job


@contextlib.contextmanager
def _damage_told(path: Path) -> Iterator[None]:
    """A backup that cannot be read again is not a file to import once more."""
    try:
        yield
    except BackendError as exc:
        raise ApiException(409, "backup.damaged", f"{path}: {exc.detail}") from exc


def prepare_check(backend: Backend, uuid: str, file: str) -> Job:
    """Read a whole backup again and compare it with the digests it holds."""
    path = one(backend, uuid, file)
    with _damage_told(path):
        appliance = backend.storage.read_appliance(path)
    held = [*appliance.disks, *appliance.state.values()]
    missing = [d.name for d in held if d.name not in appliance.sums]
    if missing:
        raise ApiException(409, "backup.no_digest", ", ".join(missing))
    total = sum(d.size for d in held) or 1

    def job(task: Task) -> dict[str, Any]:
        task.source, done = path.name, 0

        def on_read(count: int) -> None:
            nonlocal done
            done += count
            task.measure("checking", done, total)
            task.report(done / total, path.name)

        with _damage_told(path):
            for disk in held:
                backend.storage.verify_foreign(disk, appliance.sums[disk.name], on_read)
        return {"path": str(path)}

    return job


@dataclass
class ScheduledBackups:
    backend: Backend
    config: Callable[[], Config]
    tasks: TaskRegistry
    log: activity.Activity
    # Why the last one of a VM was not made: said once, not every minute.
    refused: dict[str, str] = field(default_factory=dict)
    # After a failure, the next try waits: when each VM was last tried.
    tried: dict[str, float] = field(default_factory=dict)

    def run_due(self, now: float | None = None) -> str | None:
        """Start the one backup that is due, if any; the UUID of its VM."""
        now = time.time() if now is None else now
        if any(t.kind == KIND for t in self.tasks.running()):
            return None
        for record in self.backend.vms.records():
            settings, uuid = settings_of(record.metadata), record.summary.uuid
            if uuid in self.tasks.busy():
                continue  # in a minute, then
            if settings.every is None or 0 <= now - self.tried.get(uuid, 0) < 3600:
                continue
            # One made while the clock was ahead does not hold back the next ones.
            made = [
                b.created
                for b in backups(settings.folder, uuid)
                if b.scheduled and b.created <= now
            ]
            if now - max(made, default=0) < PERIODS[settings.every]:
                continue
            try:
                job = prepare(self.backend, self.config(), uuid, scheduled=True, now=now)
            except BackendError as exc:
                if self.refused.get(uuid) != exc.code:
                    self.refused[uuid] = exc.code
                    self._tell(record, exc.code, exc.detail)
                continue
            self.refused.pop(uuid, None)
            self.tried[uuid] = now
            self._start(record, job)
            return uuid
        return None

    def _start(self, record: VmRecord, job: Job) -> None:
        def work(task: Task) -> dict[str, Any]:
            error: str | None = "task.failed"
            message = ""
            try:
                result = job(task)
                error = None
            except BackendError as exc:
                error, message = exc.code, exc.detail
                raise
            finally:
                self._tell(record, "task.cancelled" if task.cancel.is_set() else error, message)
            return result

        self.tasks.start(KIND, work, record.summary.name, vm=record.summary.uuid)

    def _tell(self, record: VmRecord, error: str | None, message: str) -> None:
        name = record.summary.name
        self.log.add(activity.Entry(time.time(), "backup.auto", "auto", name, "", error, message))


def free_space(folder: str) -> int | None:
    try:
        return shutil.disk_usage(folder).free if folder else None
    except OSError:
        return None
