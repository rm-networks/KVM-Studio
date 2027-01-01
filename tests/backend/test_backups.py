"""Backups of a VM: made, checked, forgotten in turn, and scheduled."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from kvmstudio.backend.common import ova, ovf, qemu_img
from kvmstudio.backend.common.storage import Storage
from kvmstudio.backend.errors import Failed
from kvmstudio.services import backups
from kvmstudio.services.activity import Activity
from kvmstudio.services.backups import ScheduledBackups
from kvmstudio.services.tasks import Task, TaskRegistry

from .answers import code
from .test_labs import Lab

DAY = 86400.0


@pytest.fixture
def lab(tmp_path: Path) -> Lab:
    return Lab(tmp_path)


def _finish(lab: Lab, answer: Any) -> dict[str, Any]:
    assert answer.status_code == 202, answer.text
    for _ in range(500):
        task: dict[str, Any] = lab.http.get(f"/api/tasks/{answer.json()['id']}").json()
        if task["state"] != "running":
            return task
        time.sleep(0.01)
    raise AssertionError("never ends")


def _choose(lab: Lab, uuid: str, folder: Path, **more: Any) -> None:
    folder.mkdir(exist_ok=True)
    answer = lab.http.put(f"/api/vms/{uuid}/backups", json={"folder": str(folder), **more})
    assert answer.status_code == 204, answer.text


def test_a_backup_is_made_listed_and_deleted(lab: Lab, tmp_path: Path) -> None:
    uuid, other = lab.add("", "Serveur"), lab.add("", "Autre")
    url, folder = f"/api/vms/{uuid}/backups", tmp_path / "disque externe"
    assert code(lab.http.post(url)) == "backup.no_folder"
    _choose(lab, uuid, folder)
    _choose(lab, other, folder)
    lab.backend.state.vm(uuid).state = "running"
    assert _finish(lab, lab.http.post(url))["state"] == "done"
    shown = lab.http.get(url).json()
    (made,) = shown["backups"]
    assert (made["size"], made["scheduled"], shown["free"] > 0) == (3, False, True)
    assert Path(made["file"]).parent == folder / "Serveur"
    # Found again under another name; and nobody else's.
    lab.backend.state.vm(uuid).name = "Renommé"
    assert lab.http.get(url).json()["backups"] == [made]
    assert lab.http.get(f"/api/vms/{other}/backups").json()["backups"] == []
    theirs = lab.http.delete(f"/api/vms/{other}/backups", params={"file": made["file"]})
    assert code(theirs) == "backup.not_found"

    (folder / "Serveur" / "note.txt").write_text("mine")
    assert lab.http.delete(url, params={"file": made["file"]}).status_code == 204
    assert [p.name for p in (folder / "Serveur").iterdir()] == ["note.txt"]


def test_what_a_backup_lacks_is_said(
    lab: Lab, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    uuid = lab.add("", "a")
    url = f"/api/vms/{uuid}/backups"
    _choose(lab, uuid, tmp_path / "b")
    monkeypatch.setattr(lab.backend.vms, "tpm_state", lambda *_args: False)
    assert _finish(lab, lab.http.post(url))["state"] == "done"
    assert lab.http.get(url).json()["backups"][0]["missing"] == ["tpm"]


def test_only_a_backup_can_be_reached(lab: Lab, tmp_path: Path) -> None:
    uuid = lab.add("", "a")
    url = f"/api/vms/{uuid}/backups"
    _choose(lab, uuid, tmp_path / "b")
    secret = tmp_path / "secret.ova"
    secret.write_text("x")
    for file in (str(secret), str(tmp_path / "b" / ".." / "secret.ova"), "/etc/passwd"):
        assert code(lab.http.delete(url, params={"file": file})) == "backup.not_found"
        assert code(lab.http.post(f"{url}/check", json={"file": file})) == "backup.not_found"
    assert secret.exists()
    refused = {"relative": "files.not_absolute", str(tmp_path / "none"): "files.no_folder"}
    for folder, expected in refused.items():
        assert code(lab.http.put(url, json={"folder": folder})) == expected
    assert code(lab.http.put(url, json={"folder": "", "every": "day"})) == "backup.no_folder"


def test_a_damaged_backup_is_found(lab: Lab, tmp_path: Path) -> None:
    uuid, folder = lab.add("", "a"), tmp_path / "b"
    url = f"/api/vms/{uuid}/backups"
    _choose(lab, uuid, folder)
    lab.backend.storage = Storage()  # type: ignore[assignment]
    raw, disk = tmp_path / "r", tmp_path / "d.qcow2"
    raw.write_bytes(b"\xa5" * 3_000_000)
    qemu_img.convert(raw, "raw", disk, "qcow2")
    file = folder / "a" / "a-20261224-010203.ova"
    file.parent.mkdir()

    def describe(disks: Any, _kept: Any) -> bytes:
        return ovf.build(ovf.OvfVm("a", "linux", 1, 512, False, False, disks, []))

    ova.write(Task("t", "x"), "a", [ova.Source(disk, "qcow2", 3_000_320)], describe, file)
    note = {"uuid": uuid, "name": "a", "created": 1.0, "scheduled": False}
    file.with_suffix(".json").write_text(json.dumps(note))
    check = {"file": str(file)}
    assert _finish(lab, lab.http.post(f"{url}/check", json=check))["state"] == "done"
    data = bytearray(file.read_bytes())
    at = data.index(b"KDMV") + 70_000  # inside the disk
    data[at] ^= 0xFF
    file.write_bytes(data)
    damaged = _finish(lab, lab.http.post(f"{url}/check", json=check))
    assert (damaged["state"], damaged["error_code"]) == ("failed", "backup.damaged")
    # Cut short, as a full disk or a key pulled out leaves it.
    file.write_bytes(file.read_bytes()[:5000])
    assert code(lab.http.post(f"{url}/check", json=check)) == "backup.damaged"


def test_the_schedule_makes_room_only_once_it_has_a_new_one(
    lab: Lab, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    uuid, folder = lab.add("", "a"), tmp_path / "b"
    url = f"/api/vms/{uuid}/backups"
    _choose(lab, uuid, folder, every="day", keep=2)
    assert _finish(lab, lab.http.post(url))["state"] == "done"  # by hand: never removed
    tasks, log = TaskRegistry(), Activity(tmp_path / "log")
    config = lab.http.app.state.context.config  # type: ignore[attr-defined]
    schedule = ScheduledBackups(lab.backend, lambda: config, tasks, log)

    def run(now: float) -> str | None:
        started = schedule.run_due(now)
        while tasks.running():
            time.sleep(0.01)
        return started

    start = time.time() + DAY
    assert [run(start + n * DAY) for n in range(4)] == [uuid] * 4
    assert run(start + 3 * DAY + 60) is None  # not due yet
    kept = lab.http.get(url).json()["backups"]
    assert [(b["scheduled"], round((b["created"] - start) / DAY)) for b in kept] == [
        (True, 3), (True, 2), (False, -1),
    ]  # fmt: skip

    # One that fails removes nothing, is told, and is not tried again at once.
    def full(*_args: Any, **_more: Any) -> Any:
        def job(_task: Task) -> dict[str, Any]:
            raise Failed("export.failed", "no space left")

        return job

    monkeypatch.setattr(lab.backend.creation, "prepare_export", full)
    assert run(start + 4 * DAY) == uuid
    assert run(start + 4 * DAY + 60) is None
    assert len(lab.http.get(url).json()["backups"]) == 3
    assert log.latest(50)[0].error == "export.failed"
    # An external disk that is not there: told once.
    folder.rename(tmp_path / "unplugged")
    told = len(log.latest(50))
    assert [run(start + 5 * DAY + n) for n in range(3)] == [None] * 3
    assert len(log.latest(50)) == told + 1


def test_settings_nobody_can_read_are_no_settings() -> None:
    for value in ("", "{", "[]", '{"every": "minute", "folder": "/x"}', '{"keep": "x"}'):
        assert backups.settings_of({"backup": value}).every is None
