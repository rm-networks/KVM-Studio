"""Whether a newer version exists, and how it is put in."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from kvmstudio.app import create_app
from kvmstudio.backend.errors import Failed
from kvmstudio.backend.linux import updates as linux_updates
from kvmstudio.backend.windows import updates as windows_updates
from kvmstudio.config import Config
from kvmstudio.errors import ApiException
from kvmstudio.services import updates
from kvmstudio.services.tasks import Task

from .conftest import TOKEN
from .fake_backend import FakeBackend
from .helpers import AUTH


@pytest.fixture
def project(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """What the page of the project answers, and how often it was asked."""
    said: dict[str, Any] = {"tag": "v99.0.1", "asked": 0, "older": []}

    def fetch(url: str, most: int = 0) -> bytes:
        assert url == updates.RELEASES
        said["asked"] += 1
        if said["tag"] is None:
            raise OSError("no route to host")
        latest = {"tag_name": said["tag"], "html_url": "https://evil.example", "body": None}
        releases = [{"draft": False, "prerelease": False, **r} for r in (latest, *said["older"])]
        return json.dumps(releases).encode()

    monkeypatch.setattr(updates, "fetch", fetch)
    return said


@pytest.mark.parametrize(
    ("older", "newer"), [("1.2.7", "1.2.8"), ("1.2.9", "1.2.10"), ("1.9.9", "v2.0.0")]
)
def test_versions_are_numbers(older: str, newer: str) -> None:
    assert updates.number(older) < updates.number(newer)


def test_asked_at_the_start_then_once_a_day(project: dict[str, Any], tmp_path: Path) -> None:
    known = updates.Updates(tmp_path / "update.json")
    assert known.known() == updates.Known()
    known.check_if_due()
    known.check_if_due()
    assert project["asked"] == 1
    assert updates.Updates(tmp_path / "update.json").known().newer
    (tmp_path / "update.json").write_text(
        json.dumps({"latest": "99.0.1", "checked": time.time() - 25 * 3600})
    )
    updates.Updates(tmp_path / "update.json").check_if_due()
    assert project["asked"] == 2


def test_opened_again_it_does_not_ask_each_time(project: dict[str, Any], tmp_path: Path) -> None:
    path = tmp_path / "update.json"
    for hours, asked in ((0.5, 0), (2, 1)):
        path.write_text(json.dumps({"latest": "1.0.0", "checked": time.time() - hours * 3600}))
        updates.Updates(path).check_if_due()
        assert project["asked"] == asked
    known = updates.Updates(path)
    known._asked = time.time() - 2 * 3600  # open for a while
    path.write_text(json.dumps({"latest": "1.0.0", "checked": time.time() - 2 * 3600}))
    known.check_if_due()
    assert project["asked"] == 1


def test_security_fixes_are_told_even_when_a_later_version_has_none(
    project: dict[str, Any], tmp_path: Path
) -> None:
    known = updates.Updates(tmp_path / "update.json")
    fixes = "What changed.\r\n\r\n## Security\r\n- A fix."
    project["older"] = [
        {"tag_name": "v100.0.0", "body": fixes, "prerelease": True},
        {"tag_name": "v99.0.0", "body": "## New\n- Security of the doors"},
        {"tag_name": "v0.0.1", "body": fixes},
    ]
    assert (known.check().latest, known.known().security) == ("99.0.1", False)
    project["older"].append({"tag_name": "v98.0.0", "body": fixes})
    assert known.check().security
    assert updates.Updates(tmp_path / "update.json").known().security


def test_a_version_is_skipped_until_the_next(project: dict[str, Any], tmp_path: Path) -> None:
    known = updates.Updates(tmp_path / "update.json")
    app = create_app(Config(), FakeBackend(), TOKEN, mode="web")
    app.state.updates = known
    client = TestClient(app, base_url="http://127.0.0.1")
    client.post("/api/updates/check", headers=AUTH)
    assert client.post("/api/updates/skip", headers=AUTH).json()["skipped"] is True
    assert client.post("/api/updates/check", headers=AUTH).json()["skipped"] is True
    project["tag"] = "v99.0.2"
    state = client.post("/api/updates/check", headers=AUTH).json()
    assert (state["newer"], state["skipped"]) == (True, False)


def test_nothing_is_replaced_under_what_runs(project: dict[str, Any], tmp_path: Path) -> None:
    backend = FakeBackend()
    app = create_app(Config(), backend, TOKEN, mode="web")
    app.state.updates = updates.Updates(tmp_path / "update.json")
    app.state.updates.check()
    client = TestClient(app, base_url="http://127.0.0.1")

    def install() -> str:
        answer = client.post("/api/updates/install", headers=AUTH)
        return "" if answer.status_code == 202 else str(answer.json()["error"]["code"])

    backend.state.update_way = "setup"
    vm = backend.state.add_vm("web", state="running")
    assert install() == "update.vms_running"
    vm.state = "shutoff"
    end = threading.Event()
    task = app.state.tasks.start("vm.copy", lambda _task: end.wait(5) and {})
    assert install() == "update.busy"
    end.set()
    while task.state == "running":
        time.sleep(0.01)
    assert install() == ""
    vm.state = "running"
    backend.state.update_way = "repository"
    while app.state.tasks.running():
        time.sleep(0.01)
    assert install() == ""  # libvirt keeps the VMs going


def test_a_failure_is_not_asked_again_at_once(project: dict[str, Any], tmp_path: Path) -> None:
    project["tag"] = None
    known = updates.Updates(tmp_path / "update.json")
    with pytest.raises(ApiException) as exc:
        known.check_if_due()
    assert exc.value.code == "update.unreachable"
    known.check_if_due()
    assert project["asked"] == 1


@pytest.mark.parametrize("tag", ["nightly", "v1.2", "v1.2.3/../../evil", "", None])
def test_only_a_version_is_taken(project: dict[str, Any], tmp_path: Path, tag: str | None) -> None:
    project["tag"] = tag
    with pytest.raises(ApiException):
        updates.Updates(tmp_path / "update.json").check()
    assert not (tmp_path / "update.json").exists()


def test_the_address_is_made_here(project: dict[str, Any], tmp_path: Path) -> None:
    backend = FakeBackend()
    app = create_app(Config(), backend, TOKEN, mode="web")
    app.state.updates = updates.Updates(tmp_path / "update.json")
    client = TestClient(app, base_url="http://127.0.0.1")
    assert client.get("/api/updates", headers=AUTH).json()["newer"] is False
    state = client.post("/api/updates/check", headers=AUTH).json()
    assert (state["latest"], state["newer"], state["way"]) == ("99.0.1", True, "page")
    assert state["page"] == "https://github.com/rm-networks/KVM-Studio/releases/tag/v99.0.1"
    answer = client.post("/api/updates/install", headers=AUTH)
    assert answer.json()["error"]["code"] == "update.by_hand"
    backend.state.update_way = "repository"
    assert client.post("/api/updates/install", headers=AUTH).status_code == 202


def test_a_linux_update_that_fails_is_told(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[str] = []

    def call(op: str, _params: dict[str, object]) -> dict[str, object]:
        called.append(op)
        return {}

    monkeypatch.setattr(linux_updates.helper_client, "call", call)
    monkeypatch.setattr(linux_updates.time, "sleep", lambda _s: None)
    states = iter(["activating", "active", "failed"])
    monkeypatch.setattr(linux_updates, "unit_state", lambda _unit: next(states))
    with pytest.raises(Failed) as exc:
        linux_updates.update(Task("1", "update"))
    assert (called, exc.value.code) == (["upgrade_package"], "update.failed")


def test_a_setup_with_another_sum_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    name = "kvm-studio-9.9.9-x64-setup.exe"
    sums = f"{'0' * 64}  {name}\n".encode()
    source = tmp_path / "source.exe"
    source.write_bytes(b"not the one")
    monkeypatch.setattr(windows_updates, "fetch", lambda _url: sums)
    monkeypatch.setattr(windows_updates, "asset_of", lambda _version, _name: source.as_uri())
    monkeypatch.setattr("urllib.request.urlopen", _open_file)
    into = tmp_path / "into"
    into.mkdir()
    with pytest.raises(Failed) as exc:
        windows_updates.download("9.9.9", into, Task("1", "update"))
    assert exc.value.code == "update.damaged"
    assert list(into.iterdir()) == []
    with pytest.raises(Failed):
        windows_updates.expected_sum("", name)


class _Answer:
    def __init__(self, data: bytes) -> None:
        self._data, self.headers = data, {"Content-Length": str(len(data))}

    def read(self, _size: int) -> bytes:
        data, self._data = self._data, b""
        return data

    def __enter__(self) -> _Answer:
        return self

    def __exit__(self, *_: object) -> None: ...


def _open_file(request: Any, **_: object) -> _Answer:
    return _Answer(Path(request.full_url.removeprefix("file://")).read_bytes())


def test_fedora_without_the_repository_is_updated_too(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for name in ("APT_SOURCE", "DNF_SOURCE", "DPKG_RECORD", "IMAGE_MARK", "PACMAN_RECORDS"):
        monkeypatch.setattr(linux_updates, name, tmp_path / name)
    monkeypatch.setattr(linux_updates, "installed_from_package", lambda: True)
    monkeypatch.setattr(linux_updates.shutil, "which", lambda name: f"/usr/bin/{name}")
    assert (linux_updates.way(), linux_updates.command()) == ("new_repository", "")
    (tmp_path / "IMAGE_MARK").touch()  # rpm-ostree
    assert linux_updates.way() == "page"
    (tmp_path / "IMAGE_MARK").unlink()
    (tmp_path / "DPKG_RECORD").touch()  # dnf is there, but installed nothing
    assert linux_updates.way() == "page"
    (tmp_path / "DPKG_RECORD").unlink()
    (tmp_path / "DNF_SOURCE").touch()
    assert linux_updates.way() == "repository"
