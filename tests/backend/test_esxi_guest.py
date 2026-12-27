"""The guest of a VM of an ESXi server: its files, and its console."""

from __future__ import annotations

import contextlib
import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from kvmstudio.app import create_app
from kvmstudio.config import Config
from kvmstudio.esxi import guest as esxi_guest
from kvmstudio.esxi import guest_text
from kvmstudio.pve import console as relay

from .conftest import TOKEN
from .fake_backend import FakeBackend
from .fake_esxi import PASSWORD, FakeEsxi
from .helpers import AUTH

ACCOUNT = {"user": "lea", "password": PASSWORD}


class Lab:
    def __init__(self, http: TestClient, esxi: FakeEsxi, state: Path) -> None:
        self.http, self.esxi, self.state = http, esxi, state
        esxi.add(1, "web")
        esxi.vms[1]["state"] = "poweredOn"
        body = {"host": "127.0.0.1", "port": esxi.port, "username": "root", "password": PASSWORD}
        known = http.post("/api/esxi/servers", json=body).json()["error"]["detail"]
        body["accepted_fingerprint"] = known
        self.base = f"/api/esxi/servers/{http.post('/api/esxi/servers', json=body).json()['id']}"

    def ask(self, what: str, **body: Any) -> Any:
        return self.http.post(f"{self.base}/vms/1/{what}", json={**ACCOUNT, **body})

    def finish(self, answer: Any) -> Any:
        assert answer.status_code == 202, answer.text
        for _ in range(500):
            task = self.http.get(f"/api/tasks/{answer.json()['id']}").json()
            if task["state"] != "running":
                return task
            time.sleep(0.01)
        raise AssertionError("the task never ends")


@pytest.fixture
def lab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Lab]:
    monkeypatch.setattr(esxi_guest, "_POLL_S", 0.01)
    (tmp_path / "server").mkdir()
    esxi = FakeEsxi(tmp_path / "server")
    app = create_app(Config(), FakeBackend(), TOKEN, mode="web")
    yield Lab(TestClient(app, base_url="http://127.0.0.1", headers=AUTH), esxi, tmp_path / "state")
    esxi.close()


def code(answer: Any) -> str:
    return str(answer.json()["error"]["code"])


def test_files_go_both_ways(lab: Lab, tmp_path: Path) -> None:
    here, there = tmp_path / "here", tmp_path / "there"
    (here / "été").mkdir(parents=True)
    there.mkdir()
    big = bytes(range(256)) * 8192  # more than one block
    (here / "été" / "big.bin").write_bytes(big)
    (here / "été" / "vide").touch()
    task = lab.finish(lab.ask("files/send", paths=[str(here / "été")], folder=str(there)))
    assert (task["state"], task["result"]["verified"]) == ("done", True), task
    assert (there / "été" / "big.bin").read_bytes() == big
    assert (there / "été" / "vide").read_bytes() == b""
    assert sorted(p.name for p in (there / "été").iterdir()) == ["big.bin", "vide"]
    assert sorted(lab.esxi.guest.sent) == [0, len(big)]
    assert set(lab.esxi.guest.rights) == {str(0o644)}

    back = tmp_path / "back"
    back.mkdir()
    wanted = [str(there / "été" / "big.bin")]
    task = lab.finish(lab.ask("files/fetch", paths=wanted, folder=str(back)))
    assert (task["state"], task["result"]["verified"]) == ("done", True), task
    assert (back / "big.bin").read_bytes() == big


def test_what_is_there_is_not_replaced_unasked(lab: Lab, tmp_path: Path) -> None:
    source, there = tmp_path / "note.txt", tmp_path / "there"
    source.write_text("new")
    there.mkdir()
    (there / "note.txt").write_text("old")
    send = {"paths": [str(source)], "folder": str(there)}
    assert code(lab.ask("files/send", **send)) == "guest.file_exists"
    assert (there / "note.txt").read_text() == "old"
    lab.finish(lab.ask("files/send", **send, replace=True))
    assert (there / "note.txt").read_text() == "new"


def test_the_account_is_asked_and_written_nowhere(lab: Lab, tmp_path: Path) -> None:
    source = tmp_path / "note.txt"
    source.write_text("x")
    send = {"paths": [str(source)], "folder": str(tmp_path / "server")}
    assert code(lab.ask("files/send", **send, password="wrong")) == "guest.login_failed"
    assert lab.ask("files/send", **send, user="").status_code == 422
    lab.finish(lab.ask("files/send", **send))
    lab.esxi.cuts += [0] * 3  # and when it fails
    lab.ask("files/send", **send, replace=True)
    kept = [p for p in lab.state.rglob("*") if p.is_file()]
    assert kept
    assert not any(PASSWORD.encode() in p.read_bytes() for p in kept)


def test_a_vm_without_its_tools(lab: Lab, tmp_path: Path) -> None:
    lab.esxi.faults["ListFilesInGuest"] = "GuestOperationsUnavailable"
    body = {"paths": ["/etc/fstab"], "folder": str(tmp_path)}
    assert code(lab.ask("files/fetch", **body)) == "guest.no_tools"


def test_a_busy_guest_is_waited_for(
    lab: Lab, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a.txt").write_text("a")
    folder = tmp_path / "guest"
    folder.mkdir()
    body = {"paths": [str(tmp_path / "a.txt")], "folder": str(folder)}
    lab.esxi.faults["StartProgramInGuest"] = "InvalidState"  # once
    assert lab.finish(lab.ask("files/send", **body))["state"] == "done"
    monkeypatch.setattr(esxi_guest, "_BUSY_S", 0)
    lab.esxi.faults["StartProgramInGuest"] = "InvalidState"
    task = lab.finish(lab.ask("files/send", **body, replace=True))
    assert (task["state"], task["error_code"]) == ("failed", "guest.busy")


def test_a_quiet_console_stays_open(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: dict[str, Any] = {}

    class Remote:
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield b"RFB 003.008\n"

    @contextlib.asynccontextmanager
    async def connect(url: str, **how: Any) -> AsyncIterator[Remote]:
        asked.update(how, url=url)
        yield Remote()

    monkeypatch.setattr(relay, "connect", connect)
    key = lab.http.post(f"{lab.base}/vms/1/console").json()["key"]
    url = f"ws://127.0.0.1{lab.base}/console?key={key}"
    with lab.http.websocket_connect(url, subprotocols=["binary", f"kvmstudio.{TOKEN}"]) as ws:
        assert ws.receive_bytes() == b"RFB 003.008\n"
    assert asked["url"].endswith("/ticket/t1")
    # The server hangs up at the first ping, 20 s after the picture stopped moving.
    assert asked["ping_interval"] is None


def test_text_goes_through_the_clipboard_of_the_guest(
    lab: Lab, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The fake guest is this computer: its real clipboard is left alone.
    held = tmp_path / "clipboard"
    monkeypatch.setattr(guest_text, "_SET", f'cat "$1" > {held}')
    monkeypatch.setattr(guest_text, "_GET", f"[ -e {held} ] || exit 23; base64 < {held}")
    assert code(lab.ask("clipboard/fetch")) == "guest.no_text"
    words = 'l\'été "100 %" $HOME\n€\n'
    assert lab.ask("clipboard/send", text=words).status_code == 204
    assert lab.ask("clipboard/fetch").json() == {"text": words}
    assert code(lab.ask("clipboard/send", text="a", password="other")) == "guest.login_failed"
    assert code(lab.ask("clipboard/send", text="é" * 600_000)) == "guest.text_too_long"
    # Neither the text nor the password stays in a file of the guest or of this computer.
    assert not list((tmp_path / "server").glob("out-*"))


def test_a_locked_windows_is_not_a_wrong_password(lab: Lab) -> None:
    lab.esxi.vms[1]["guest"] = "windows9_64Guest"
    lab.esxi.guest.locked = True
    assert code(lab.ask("clipboard/fetch", password="other")) == "guest.login_failed"
    assert code(lab.ask("clipboard/fetch")) == "guest.no_session"
    assert code(lab.ask("clipboard/send", text="a")) == "guest.no_session"


def test_the_tools_of_the_server(lab: Lab) -> None:
    vm = lab.esxi.vms[1]
    url = f"{lab.base}/vms/1/guest-tools"
    vm["guest"] = "debian12_64Guest"
    found = lab.http.get(url).json()
    assert (found["family"], found["agent"], found["inserted"]) == ("linux", True, False)
    assert "open-vm-tools" in found["linux_command"]
    assert lab.http.post(url, json={"family": "windows"}).status_code == 200
    assert "MountToolsInstaller" in lab.esxi.calls
    lab.esxi.faults["MountToolsInstaller"] = "InvalidState"
    assert code(lab.http.post(url, json={"family": "windows"})) == "guest.no_tools_cd"
    vm["state"] = "poweredOff"
    assert code(lab.http.post(url, json={"family": "windows"})) == "guest.no_tools"
