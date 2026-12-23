"""Files copied to and from a guest through its agent."""

from __future__ import annotations

import base64
import itertools
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from kvmstudio.app import create_app
from kvmstudio.backend.errors import Conflict
from kvmstudio.config import Config
from kvmstudio.services import guest_files
from kvmstudio.services.guest_files import PIECE

from .fake_backend import FakeBackend
from .fake_pve import FakePve
from .test_pve import Studio, certificate, code, pve, studio  # noqa: F401 (fixtures)


class Agent:
    """guest-file-* on a dictionary."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.open: dict[int, tuple[str, int]] = {}
        self._handles = itertools.count(1000)
        self.disabled = False

    def __call__(self, command: str, arguments: dict[str, Any]) -> Any:
        if self.disabled:
            raise Conflict("guest.refused", f"Command {command} has been disabled")
        if command == "guest-file-open":
            path, mode = arguments["path"], arguments["mode"]
            if mode == "wb":
                self.files[path] = b""
            elif path not in self.files:
                raise Conflict("guest.refused", f"failed to open file '{path}': No such file")
            handle = next(self._handles)
            self.open[handle] = (path, 0)
            return handle
        handle = arguments["handle"]
        path, at = self.open[handle]
        if command == "guest-file-close":
            del self.open[handle]
        elif command == "guest-file-write":
            # Takes a part only, as the real one may.
            data = base64.b64decode(arguments["buf-b64"])
            assert len(data) <= PIECE
            data = data[:40_000]
            self.files[path] += data
            return {"count": len(data), "eof": False}
        elif command == "guest-file-read":
            data = self.files[path][at : at + arguments["count"]]
            self.open[handle] = (path, at + len(data))
            end = at + len(data) >= len(self.files[path])
            return {"count": len(data), "buf-b64": base64.b64encode(data).decode(), "eof": end}
        return {}


@pytest.fixture
def lab(tmp_path: Path) -> tuple[TestClient, Agent, str]:
    backend, agent = FakeBackend(), Agent()
    backend.state.agent = agent
    vm = backend.state.add_vm("web", state="running").uuid
    app = create_app(Config(), backend, "t", mode="web")
    headers = {"Authorization": "Bearer t"}
    http = TestClient(app, base_url="http://127.0.0.1", headers=headers)
    return http, agent, f"/api/vms/{vm}/files"


def _end(http: TestClient, answer: Any) -> dict[str, Any]:
    assert answer.status_code == 202, answer.text
    for _ in range(500):
        task: dict[str, Any] = http.get(f"/api/tasks/{answer.json()['id']}").json()
        if task["state"] != "running":
            return task
        time.sleep(0.01)
    raise AssertionError("the task never ends")


def test_a_file_goes_and_comes_back(lab: tuple[TestClient, Agent, str], tmp_path: Path) -> None:
    http, agent, url = lab
    data = bytes(range(256)) * 9000  # more than two blocks
    source = tmp_path / "photo été.bin"
    source.write_bytes(data)
    body = {"path": str(source), "folder": "/srv"}
    task = _end(http, http.post(f"{url}/send", json=body))
    assert task["result"] == {"path": "/srv/photo été.bin"}
    assert agent.files == {"/srv/photo été.bin": data}
    # Never over a file of the guest without being told to.
    assert code(http.post(f"{url}/send", json=body)) == "guest.file_exists"
    assert _end(http, http.post(f"{url}/send", json={**body, "replace": True}))["state"] == "done"

    back = {"path": "/srv/photo été.bin", "folder": str(tmp_path)}
    task = _end(http, http.post(f"{url}/fetch", json=back))
    # Nor over a file of this computer.
    assert task["result"] == {"path": str(tmp_path / "photo été (2).bin")}
    assert (tmp_path / "photo été (2).bin").read_bytes() == data
    assert not list(tmp_path.glob(".*.part"))
    assert agent.open == {}


def test_windows_paths(lab: tuple[TestClient, Agent, str], tmp_path: Path) -> None:
    http, agent, url = lab
    (tmp_path / "a.txt").write_text("a")
    body = {"path": str(tmp_path / "a.txt"), "folder": "C:\\Users\\Public"}
    _end(http, http.post(f"{url}/send", json=body))
    assert list(agent.files) == ["C:\\Users\\Public\\a.txt"]
    back = {"path": "C:\\Users\\Public\\a.txt", "folder": str(tmp_path)}
    assert _end(http, http.post(f"{url}/fetch", json=back))["result"] == {
        "path": str(tmp_path / "a (2).txt")
    }


def test_what_is_refused(
    lab: tuple[TestClient, Agent, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    http, agent, url = lab
    agent.files = {"/etc/motd": b"hello", "/..": b"x"}
    for path in ("motd", "/etc/", "/..", "/a\nb"):
        answer = http.post(f"{url}/fetch", json={"path": path, "folder": str(tmp_path)})
        assert code(answer) == "guest.bad_path", path
    gone = {"path": "/etc/none", "folder": str(tmp_path)}
    assert code(http.post(f"{url}/fetch", json=gone)) == "guest.no_file"
    # A guest that never stops sending does not fill the disk.
    monkeypatch.setattr(guest_files, "KEEP_FREE", 2**60)
    task = _end(http, http.post(f"{url}/fetch", json={**gone, "path": "/etc/motd"}))
    assert (task["state"], task["error_code"]) == ("failed", "files.disk_full")
    assert [f.name for f in tmp_path.iterdir() if f.name != "state"] == []
    agent.disabled = True
    answer = http.post(f"{url}/fetch", json={**gone, "path": "/etc/motd"})
    assert code(answer) == "guest.files_disabled"


def test_files_of_a_vm_of_a_server(studio: Studio, pve: FakePve, tmp_path: Path) -> None:  # noqa: F811
    pve.add(100, status="running")
    url = f"{studio.connect()}/vms/100/files"
    data = bytes(range(251)) * 6000
    source = tmp_path / "a.bin"
    source.write_bytes(data)
    body = {"path": str(source), "folder": "/srv"}
    assert studio.finish(studio.http.post(f"{url}/send", json=body))["state"] == "done"
    assert pve.guest_files["/srv/a.bin"] == data
    sent = pve.called("POST", ".*/agent/exec")
    assert len(sent) == len(data) // PIECE + 1
    # The API takes no more for the input of a command.
    assert max(len(form["input-data"]) for form in sent) <= 65536
    back = {"path": "/srv/a.bin", "folder": str(tmp_path)}
    done = studio.finish(studio.http.post(f"{url}/fetch", json=back))
    assert Path(done["result"]["path"]).read_bytes() == data
    pve.guest_files = None  # type: ignore[assignment]
    assert code(studio.http.post(f"{url}/send", json=body)) == "guest.no_agent"
