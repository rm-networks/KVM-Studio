"""Backups and snapshots made while KVM Studio is closed."""

from __future__ import annotations

import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from kvmstudio.app import create_app
from kvmstudio.backend.errors import Conflict
from kvmstudio.backend.linux import timer
from kvmstudio.config import Config
from kvmstudio.services import backups, scheduled
from kvmstudio.services.activity import Activity
from kvmstudio.services.scheduled import Turn, run
from kvmstudio.services.tasks import Task

from .fake_backend import FakeBackend


@pytest.fixture(autouse=True)
def turn(monkeypatch: pytest.MonkeyPatch) -> Turn:
    monkeypatch.setattr(scheduled, "POLL_S", 0.01)
    monkeypatch.setattr(scheduled, "turn", Turn())
    return scheduled.turn


@pytest.fixture
def saved(tmp_path: Path) -> tuple[FakeBackend, str, Path]:
    """A VM with a daily backup."""
    folder = tmp_path / "backups"
    folder.mkdir()
    backend = FakeBackend()
    uuid = backend.state.add_vm("web").uuid
    backups.set_settings(backend, Config(), uuid, backups.Settings(str(folder), "day", 2))
    return backend, uuid, folder


def test_what_is_due_is_made_once(
    saved: tuple[FakeBackend, str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    backend, uuid, folder = saved
    closed: list[bool] = []
    monkeypatch.setattr(backend, "close", lambda: closed.append(True), raising=False)
    assert run(Config(), lambda _config: backend) == 0
    (made,) = backups.backups(str(folder), uuid)
    assert made.scheduled
    assert run(Config(), lambda _config: backend) == 0
    assert len(backups.backups(str(folder), uuid)) == 1
    assert closed == [True, True]
    assert [(e.kind, e.who, e.error) for e in Activity().latest(9)] == [
        ("backup.auto", "auto", None)
    ]


def test_nothing_is_made_while_kvm_studio_is_open(saved: tuple[FakeBackend, str, Path]) -> None:
    backend, _uuid, folder = saved
    other = Turn()
    assert other.take()
    assert run(Config(), lambda _config: backend) == 0
    assert list(folder.iterdir()) == []
    other.release()
    assert scheduled.turn.take()


def test_a_refusal_is_told_once_and_a_failure_waits(
    saved: tuple[FakeBackend, str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    backend, _uuid, folder = saved
    folder.rmdir()
    for _ in range(2):
        run(Config(), lambda _config: backend)
    assert [e.error for e in Activity().latest(9)] == ["files.no_folder"]
    folder.mkdir()
    tried: list[int] = []

    def fail(*_a: Any, **_k: Any) -> Any:
        def job(_task: Task) -> dict[str, Any]:
            tried.append(1)
            raise Conflict("export.failed", "no")

        return job

    monkeypatch.setattr(backups, "prepare", fail)
    for _ in range(2):
        run(Config(), lambda _config: backend)
    assert tried == [1]


def test_the_one_that_opens_takes_over(
    saved: tuple[FakeBackend, str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """On Windows, where a VM answers to one program at a time."""
    backend, _uuid, _folder = saved
    started = threading.Event()

    def long(*_a: Any, **_k: Any) -> Any:
        def job(task: Task) -> dict[str, Any]:
            started.set()
            while True:
                task.report(0.5)
                time.sleep(0.01)

        return job

    monkeypatch.setattr(backups, "prepare", long)
    working = threading.Thread(target=run, args=(Config(), lambda _config: backend))
    working.start()
    assert started.wait(5)
    opened = Turn()
    monkeypatch.setattr(scheduled, "turn", opened)
    # The one at work has its own, as another process would.
    scheduled.take_over(5)
    assert opened.take()
    working.join(5)
    assert not working.is_alive()
    assert not scheduled._stop_file().exists()


def test_the_system_is_asked_only_when_it_is_needed(tmp_path: Path) -> None:
    backend = FakeBackend()
    uuid = backend.state.add_vm("web").uuid
    app = create_app(Config(), backend, "t", mode="web")
    http = TestClient(app, base_url="http://127.0.0.1", headers={"Authorization": "Bearer t"})
    body = {"folder": str(tmp_path), "every": "day", "keep": 3}
    assert http.put(f"/api/vms/{uuid}/backups", json=body).status_code == 204
    assert backend.state.works_when_closed
    assert http.put(f"/api/vms/{uuid}/backups", json={**body, "every": None}).status_code == 204
    assert not backend.state.works_when_closed
    # A VM deleted elsewhere: the next start ends the schedule.
    backend.state.works_when_closed = True
    assert run(Config(), lambda _config: backend) == 0
    assert not backend.state.works_when_closed


@pytest.mark.skipif(sys.platform == "win32", reason="systemd")
def test_the_timer_of_the_session(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[list[str]] = []

    def systemctl(command: list[str], **_k: Any) -> Any:
        asked.append(command[1:])
        return subprocess.CompletedProcess(command, 1 if "is-enabled" in command else 0)

    monkeypatch.setattr(timer.shutil, "which", lambda name: name)
    monkeypatch.setattr(timer.subprocess, "run", systemctl)
    timer.enable(True)
    assert asked == []  # run from its sources, it has no unit
    monkeypatch.setattr(timer, "installed_from_package", lambda: True)
    timer.enable(False)
    timer.enable(True)
    unit = "kvm-studio-scheduled.timer"
    look = ["--user", "is-enabled", "--quiet", unit]
    assert asked == [look, look, ["--user", "enable", "--now", "--quiet", unit]]
