"""What a power cut, a full disk or a wrong clock leaves behind: nothing lost, nothing stuck."""

from __future__ import annotations

import asyncio
import errno
import json
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from kvmstudio import app, private_files
from kvmstudio.backend import BackendError
from kvmstudio.backend.common import disk_files, ova, qemu_img
from kvmstudio.backend.common.qemu_img import QemuImgError
from kvmstudio.backend.common.storage import Storage
from kvmstudio.backend.errors import Failed
from kvmstudio.backend.types import DiskRef
from kvmstudio.config import (
    Config,
    ConfigError,
    StorageSettings,
    WebSettings,
    load_config,
    save_config,
)
from kvmstudio.errors import ApiException
from kvmstudio.events import EventHub
from kvmstudio.private_files import write_private
from kvmstudio.services import backups, library
from kvmstudio.services.activity import Activity
from kvmstudio.services.tasks import Task, TaskRegistry

from .fake_backend import FakeBackend


def test_settings_are_on_the_disk_before_they_take_their_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    done: list[str] = []
    fsync, replace = os.fsync, os.replace

    def flushed(fd: int) -> None:
        done.append("sync")
        fsync(fd)

    def named(old: Any, new: Any) -> None:
        done.append("name")
        replace(old, new)

    monkeypatch.setattr(os, "fsync", flushed)
    monkeypatch.setattr(os, "replace", named)
    save_config(Config(web=WebSettings(port=50000)), tmp_path / "config.toml")
    assert done[:2] == ["sync", "name"]
    assert load_config(tmp_path / "config.toml").web.port == 50000


def test_a_full_disk_leaves_the_former_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "config.toml"
    save_config(Config(web=WebSettings(port=50000)), path)

    def full(_fd: int) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(os, "fsync", full)
    with pytest.raises(OSError, match="No space"):
        save_config(Config(web=WebSettings(port=50001)), path)
    assert load_config(path).web.port == 50000
    assert [p.name for p in tmp_path.iterdir()] == ["config.toml"]


def test_two_writers_do_not_mix(tmp_path: Path) -> None:
    path = tmp_path / "servers.json"
    texts = [json.dumps([letter] * 5000).encode() for letter in "ab"]

    def write(text: bytes) -> None:
        for _ in range(20):
            write_private(path, text)

    threads = [threading.Thread(target=write, args=(text,)) for text in texts]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert path.read_bytes() in texts


@pytest.mark.parametrize("content", [b"\0" * 300, b"\xff\xfe\x00", b"[web"])
def test_damaged_settings_are_named(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "config.toml"
    path.write_bytes(content)
    with pytest.raises(ConfigError, match=r"config\.toml"):
        load_config(path)


def test_a_share_that_cannot_flush_still_takes_an_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused(_fd: int) -> None:
        raise OSError(errno.EINVAL, "Invalid argument")

    monkeypatch.setattr(os, "fsync", refused)
    (tmp_path / "made").write_bytes(b"x")
    ova._place(tmp_path / "made", tmp_path / "vm.ova")
    assert (tmp_path / "vm.ova").read_bytes() == b"x"


def test_a_disk_moved_to_a_full_place_stays_where_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, dest = tmp_path / "disk.qcow2", tmp_path / "there.qcow2"
    source.write_bytes(b"data")

    def another_device(_src: Any, _dest: Any) -> None:
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    def full(_src: Any, target: Path) -> None:
        target.write_bytes(b"da")
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(os, "rename", another_device)
    with monkeypatch.context() as broken:
        broken.setattr(shutil, "copy2", full)
        with pytest.raises(OSError, match="No space"):
            disk_files.move_file(source, dest)
    assert (source.read_bytes(), dest.exists()) == (b"data", False)
    disk_files.move_file(source, dest)
    assert (source.exists(), dest.read_bytes()) == (False, b"data")


class Backups:
    def __init__(self, tmp_path: Path) -> None:
        self.backend = FakeBackend()
        self.uuid = self.backend.state.add_vm("web").uuid
        self.folder = tmp_path / "saved"
        self.folder.mkdir()
        self.config = Config()
        settings = backups.Settings(str(self.folder), "day", 2)
        backups.set_settings(self.backend, self.config, self.uuid, settings)

    def note(self, created: float) -> None:
        """A backup as one of the schedule leaves it."""
        place = self.folder / "web"
        place.mkdir(exist_ok=True)
        name = f"web-20260101-{int(created) % 1000000:06d}"
        (place / f"{name}.ova").write_bytes(b"x")
        note = {"uuid": self.uuid, "name": "web", "created": created, "scheduled": True}
        (place / f"{name}.json").write_text(json.dumps(note))


def test_a_backup_has_its_note_before_its_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given = Backups(tmp_path)
    seen: list[bool] = []

    def export(_uuid: str, dest: Path, *, live: bool, keep: Any) -> Any:
        def write(_task: Task) -> dict[str, Any]:
            work = tmp_path / "work"
            work.mkdir()
            keep(work)
            seen.append(dest.with_suffix(".json").exists() and not dest.exists())
            raise ApiException(409, "export.failed", "the disk is full")

        return write

    monkeypatch.setattr(given.backend.creation, "prepare_export", export)
    job = backups.prepare(given.backend, given.config, given.uuid)
    with pytest.raises(ApiException):
        job(Task("t", "backup"))
    assert seen == [True]
    assert list(given.folder.iterdir()) == [], "a failure leaves neither of them"


def test_a_clock_that_was_ahead_does_not_stop_the_backups(tmp_path: Path) -> None:
    given, now = Backups(tmp_path), 1_800_000_000.0
    log = Activity(tmp_path / "log")
    due = backups.ScheduledBackups(given.backend, lambda: given.config, TaskRegistry(log), log)
    given.note(now - 60)
    assert due.run_due(now) is None
    for note in given.folder.glob("web/*"):
        note.unlink()
    given.note(now + 400 * 86400)
    due.tried[given.uuid] = now + 400 * 86400
    assert due.run_due(now) == given.uuid


def test_what_is_said_from_a_thread_is_heard_at_once() -> None:
    async def listen() -> list[Any]:
        hub = EventHub(FakeBackend(), lambda _uuid: None)
        hub._loop = asyncio.get_running_loop()
        queue = hub.subscribe()
        getter = asyncio.create_task(queue.get())
        await asyncio.sleep(0)
        # Nothing else wakes the loop up here: a message put aside would wait for ever.
        threading.Timer(0.05, hub.broadcast, args=({"type": "library.changed"},)).start()
        first = await asyncio.wait_for(getter, 5)
        hub.broadcast({"type": "connection", "state": "lost"})
        return [first["type"], queue.get_nowait()["type"]]

    assert asyncio.run(listen(), debug=True) == ["library.changed", "connection"]


def test_the_work_done_on_the_side_goes_on_after_any_error() -> None:
    turns: list[int] = []

    def work() -> None:
        turns.append(1)
        raise ValueError("something nobody thought of")

    async def run() -> None:
        going = asyncio.create_task(app.again(work, 0.001))
        while len(turns) < 3:
            await asyncio.sleep(0.001)
        going.cancel()

    asyncio.run(asyncio.wait_for(run(), 10))


def test_nothing_is_flushed_on_a_folder_that_is_gone(tmp_path: Path) -> None:
    private_files.sync_folder(tmp_path / "gone")


def test_a_full_disk_does_not_leave_a_task_running(tmp_path: Path) -> None:
    registry, full = TaskRegistry(), Path("/dev/full")
    if not full.exists():
        pytest.skip("no /dev/full here")

    def work(task: Task) -> dict[str, Any]:
        task.leftovers._file = full.open("w", encoding="utf-8")
        task.leftovers.add_folder(tmp_path / "vm")
        raise OSError(errno.ENOSPC, "No space left on device")

    task = registry.start("copy", work, vm="an-id")
    deadline = time.monotonic() + 5
    while task.state == "running" and time.monotonic() < deadline:
        time.sleep(0.01)
    assert (task.state, registry.busy()) == ("failed", {})


class Library:
    """A VM in its own folder, with a disk that rests on another one beside it."""

    def __init__(self, tmp_path: Path) -> None:
        self.backend = FakeBackend()
        self.config = Config(storage=StorageSettings(vm_default_location=tmp_path))
        self.root = tmp_path / "KVM-Studio" / "VM"
        self.disk = self.root / "Labs" / "web" / "web.qcow2"
        self.disk.parent.mkdir(parents=True)
        (self.root / "Prod").mkdir()
        self.disk.write_bytes(b"x")
        disk = DiskRef("disk", "file", str(self.disk), "vda", False, (), "qcow2")
        self.vm = self.backend.state.add_vm("web", disks=[disk])
        library.set_folder(self.backend, self.vm.uuid, "Labs", self.config)

    def state(self) -> tuple[str | None, str, bool]:
        return self.vm.disks[0].path, self.vm.metadata["folder"], self.disk.exists()


@pytest.mark.parametrize("what", ["vm", "folder"])
def test_a_move_that_fails_is_undone_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, what: str
) -> None:
    given = Library(tmp_path)
    before, real = given.state(), given.backend.vms.set_metadata
    calls: list[dict[str, str]] = []

    def cut(uuid: str, **values: str) -> None:
        calls.append(values)
        if len(calls) == 1:
            raise Failed("libvirt.unreachable", "the connection was cut")
        real(uuid, **values)

    monkeypatch.setattr(given.backend.vms, "set_metadata", cut)
    move, args = {
        "vm": (library.move_vm, (given.vm.uuid, "Prod")),
        "folder": (library.rename_folder, ("Labs", "Tests")),
    }[what]
    with pytest.raises(BackendError, match="cut"):
        move(given.backend, given.config, *args)
    assert given.state() == before
    assert sorted(p.name for p in given.root.iterdir()) == ["Labs", "Prod"]


def ended(work: Any) -> Task:
    task = TaskRegistry().start("copy", work)
    deadline = time.monotonic() + 5
    while task.state == "running" and time.monotonic() < deadline:
        time.sleep(0.01)
    return task


def test_what_stopped_a_task_is_named() -> None:
    def full(_task: Task) -> dict[str, Any]:
        raise QemuImgError("qemu-img: error while writing: No space left on device")

    assert ended(full).error_code == "host.no_space"


def test_a_full_disk_is_named_by_a_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def full(*_args: Any, **_options: Any) -> None:
        raise QemuImgError("qemu-img: error while writing at byte 2132: Disk quota exceeded")

    monkeypatch.setattr(qemu_img, "convert_progress", full)
    monkeypatch.setattr(qemu_img, "convert", full)
    copy = tmp_path / "copy.qcow2"
    with pytest.raises(BackendError) as told:
        Storage().convert(tmp_path / "a", "raw", copy, "qcow2")
    assert told.value.code == "host.no_space"
    with pytest.raises(BackendError) as told:
        Storage().copy_with_progress(tmp_path / "a", "raw", copy, "qcow2", lambda _: None)
    assert told.value.code == "host.no_space"


def test_a_full_disk_is_named_by_an_export(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_args: Any) -> Path:
        raise QemuImgError("qemu-img: error while writing at byte 5: Invalid argument")

    monkeypatch.setattr(ova, "_archive", broken)
    folder = tmp_path / "there"
    folder.mkdir()
    usage = shutil.disk_usage(tmp_path)
    for free, code in ((usage.free, "export.failed"), (1000, "export.no_space")):
        monkeypatch.setattr(
            shutil, "disk_usage", lambda _path, free=free: usage._replace(free=free)
        )
        with pytest.raises(BackendError) as told:
            ova.write(Task("t", "export"), "web", [], lambda *_: b"", folder / "web.ova")
        assert told.value.code == code
        assert list(folder.iterdir()) == []


def test_the_note_of_a_backup_that_was_cut_goes_with_the_next(tmp_path: Path) -> None:
    given = Backups(tmp_path)
    given.note(1_700_000_001)
    given.note(1_700_000_002)
    (given.folder / "web" / "web-20260101-000001.ova").unlink()
    (given.folder / "web" / "mine.json").write_text("{}")
    backups._forget_cut(given.folder / "web", "another")
    assert len(list(given.folder.glob("web/*.json"))) == 3
    backups._forget_cut(given.folder / "web", given.uuid)
    left = sorted(p.name for p in given.folder.glob("web/*"))
    assert left == ["mine.json", "web-20260101-000002.json", "web-20260101-000002.ova"]
