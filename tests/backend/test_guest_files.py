"""Files copied to and from a guest through its agent."""

from __future__ import annotations

import base64
import itertools
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from kvmstudio.app import create_app
from kvmstudio.backend.errors import Conflict
from kvmstudio.config import Config
from kvmstudio.errors import ApiException
from kvmstudio.services import guest_files, patience, unfinished
from kvmstudio.services.guest_files import PIECE

from .answers import code
from .fake_backend import FakeBackend
from .fake_pve import FakePve
from .test_pve import Studio, certificate, pve, studio  # noqa: F401 (fixtures)


class Agent:
    """guest-file-* on a dictionary."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.open: dict[int, tuple[str, int]] = {}
        self._handles = itertools.count(1000)
        self.disabled = False
        # Commands: how each one ended; None where the guest forbids them.
        self.ended: list[tuple[int, bytes]] | None = None

    def __call__(self, command: str, arguments: dict[str, Any]) -> Any:
        if self.disabled:
            raise Conflict("guest.refused", f"Command {command} has been disabled")
        if command == "guest-exec":
            if self.ended is None:
                raise Conflict("guest.refused", "Command guest-exec has been disabled")
            self.ended.append(self.execute([arguments["path"], *arguments["arg"]]))
            return {"pid": len(self.ended) - 1}
        if command == "guest-exec-status":
            assert self.ended is not None
            exit_code, said = self.ended[arguments["pid"]]
            said = base64.b64encode(said).decode()
            return {"exited": True, "exitcode": exit_code, "out-data": said}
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

    def execute(self, command: list[str]) -> tuple[int, bytes]:
        raise AssertionError(command)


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
    body = {"paths": [str(source)], "folder": "/srv"}
    task = _end(http, http.post(f"{url}/send", json=body))
    assert task["result"] == {"path": "/srv/photo été.bin", "files": 1, "verified": False}
    assert agent.files == {"/srv/photo été.bin": data}
    # Never over a file of the guest without being told to.
    assert code(http.post(f"{url}/send", json=body)) == "guest.file_exists"
    assert _end(http, http.post(f"{url}/send", json={**body, "replace": True}))["state"] == "done"

    back = {"paths": ["/srv/photo été.bin"], "folder": str(tmp_path)}
    task = _end(http, http.post(f"{url}/fetch", json=back))
    # Nor over a file of this computer.
    assert task["result"]["path"] == str(tmp_path / "photo été (2).bin")
    assert (tmp_path / "photo été (2).bin").read_bytes() == data
    assert not list(tmp_path.glob(".*.part"))
    assert agent.open == {}


def test_windows_paths(lab: tuple[TestClient, Agent, str], tmp_path: Path) -> None:
    http, agent, url = lab
    (tmp_path / "a.txt").write_text("a")
    body = {"paths": [str(tmp_path / "a.txt")], "folder": "C:\\Users\\Public"}
    _end(http, http.post(f"{url}/send", json=body))
    assert list(agent.files) == ["C:\\Users\\Public\\a.txt"]
    back = {"paths": ["C:\\Users\\Public\\a.txt"], "folder": str(tmp_path)}
    assert _end(http, http.post(f"{url}/fetch", json=back))["result"]["path"] == str(
        tmp_path / "a (2).txt"
    )


def test_what_is_refused(
    lab: tuple[TestClient, Agent, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    http, agent, url = lab
    agent.files = {"/etc/motd": b"hello", "/..": b"x"}
    for path in ("motd", "/etc/", "/..", "/a\nb"):
        answer = http.post(f"{url}/fetch", json={"paths": [path], "folder": str(tmp_path)})
        assert code(answer) == "guest.bad_path", path
    gone = {"paths": ["/etc/none"], "folder": str(tmp_path)}
    assert code(http.post(f"{url}/fetch", json=gone)) == "guest.no_file"
    # A guest that never stops sending does not fill the disk.
    monkeypatch.setattr(guest_files, "KEEP_FREE", 2**60)
    task = _end(http, http.post(f"{url}/fetch", json={**gone, "paths": ["/etc/motd"]}))
    assert (task["state"], task["error_code"]) == ("failed", "files.disk_full")
    assert [f.name for f in tmp_path.iterdir() if f.name != "state"] == []
    agent.disabled = True
    answer = http.post(f"{url}/fetch", json={**gone, "paths": ["/etc/motd"]})
    assert code(answer) == "guest.files_disabled"


def test_files_of_a_vm_of_a_server(studio: Studio, pve: FakePve, tmp_path: Path) -> None:  # noqa: F811
    pve.add(100, status="running")
    url = f"{studio.connect()}/vms/100/files"
    data = bytes(range(251)) * 6000
    source = tmp_path / "a.bin"
    source.write_bytes(data)
    body = {"paths": [str(source)], "folder": "/srv"}
    assert studio.finish(studio.http.post(f"{url}/send", json=body))["state"] == "done"
    assert pve.guest_files["/srv/a.bin"] == data
    sent = [f for f in pve.called("POST", ".*/agent/exec") if "input-data" in f]
    assert len(sent) == len(data) // PIECE + 1
    # The API takes no more for the input of a command.
    assert max(len(form["input-data"]) for form in sent) <= 65536
    back = {"paths": ["/srv/a.bin"], "folder": str(tmp_path)}
    done = studio.finish(studio.http.post(f"{url}/fetch", json=back))
    assert Path(done["result"]["path"]).read_bytes() == data
    assert done["result"]["verified"]

    # Accents never reach the API as they are: they would hang the agent.
    odd = tmp_path / "été à l'aube.txt"
    odd.write_text("é")
    body = {"paths": [str(odd)], "folder": "/srv"}
    assert studio.finish(studio.http.post(f"{url}/send", json=body))["result"]["verified"]
    assert code(studio.http.post(f"{url}/send", json=body)) == "guest.file_exists"
    back = {"paths": [f"/srv/{odd.name}"], "folder": str(tmp_path)}
    done = studio.finish(studio.http.post(f"{url}/fetch", json=back))
    assert Path(done["result"]["path"]).read_text() == "é"
    assert sorted(pve.guest_files) == ["/srv/a.bin", f"/srv/{odd.name}"]  # nothing left over
    pve.guest_files = None  # type: ignore[assignment]
    assert code(studio.http.post(f"{url}/send", json=body)) == "guest.no_agent"


# With a real agent, which runs here as the person testing: its "guest" is this computer.

needs_agent = pytest.mark.skipif(shutil.which("qemu-ga") is None, reason="no QEMU guest agent")


class RealAgent:
    def __init__(self, folder: Path) -> None:
        path = folder / "agent.sock"
        self.process = subprocess.Popen(  # noqa: S603
            [shutil.which("qemu-ga") or "", "-m", "unix-listen", "-p", str(path), "-t", str(folder),
             "-f", str(folder / "agent.pid"), "-l", str(folder / "agent.log")]
        )  # fmt: skip
        for _ in range(200):
            if path.exists():
                break
            time.sleep(0.02)
        self._socket = socket.socket(socket.AF_UNIX)
        self._socket.settimeout(10)
        self._socket.connect(str(path))
        self._stream = self._socket.makefile("rwb")
        self._one = threading.Lock()

    def __call__(self, command: str, arguments: dict[str, Any]) -> Any:
        message = {"execute": command, "arguments": arguments}
        with self._one:  # as libvirt does: a file may be closed while another is read
            self._stream.write(json.dumps(message).encode() + b"\n")
            self._stream.flush()
            answer = json.loads(self._stream.readline())
        if "error" in answer:
            raise Conflict("guest.refused", answer["error"]["desc"])
        return answer["return"]

    def close(self) -> None:
        self._stream.close()
        self._socket.close()
        self.process.kill()  # it holds nothing: its files are in the folder of the test
        self.process.wait(10)


@pytest.fixture
def real(tmp_path: Path) -> Iterator[tuple[TestClient, str]]:
    # A socket has a short path, whatever the folder of the test.
    with tempfile.TemporaryDirectory(prefix="ks-") as short:
        agent = RealAgent(Path(short))
        backend = FakeBackend()
        backend.state.agent = agent
        vm = backend.state.add_vm("web", state="running").uuid
        app = create_app(Config(), backend, "t", mode="web")
        headers = {"Authorization": "Bearer t"}
        yield TestClient(app, base_url="http://127.0.0.1", headers=headers), f"/api/vms/{vm}/files"
        agent.close()


@needs_agent
def test_folders_and_files_with_a_real_agent(real: tuple[TestClient, str], tmp_path: Path) -> None:
    http, url = real
    here, guest, back = (tmp_path / n for n in ("ici", "invité's $HOME", "retour"))
    (here / "projet/vide").mkdir(parents=True)
    (here / "projet/sous dossier").mkdir()
    guest.mkdir()
    back.mkdir()
    data = bytes(range(256)) * 9000
    (here / "projet/-rf").write_bytes(data)
    (here / 'projet/sous dossier/a"b\\c;$(x).txt').write_text("texte")
    (here / "projet/lien").symlink_to("/etc/passwd")
    (here / "seul.txt").write_text("seul")
    body = {"paths": [str(here / "projet"), str(here / "seul.txt")], "folder": str(guest)}
    task = _end(http, http.post(f"{url}/send", json=body))
    assert task["state"] == "done", (task["error_code"], task["error_detail"])
    assert task["result"] == {"path": str(guest / "projet"), "files": 3, "verified": True}
    arrived = {str(p.relative_to(guest)) for p in guest.rglob("*")}
    # A link is not followed: what it points at was not chosen.
    assert arrived == {
        "projet", "projet/vide", "projet/-rf", "projet/sous dossier",
        'projet/sous dossier/a"b\\c;$(x).txt', "seul.txt",
    }  # fmt: skip
    assert (guest / "projet/-rf").read_bytes() == data

    assert code(http.post(f"{url}/send", json=body)) == "guest.file_exists"
    # What a file replaces keeps its rights.
    (guest / "seul.txt").chmod(0o640)
    (here / "seul.txt").write_text("changé")
    assert _end(http, http.post(f"{url}/send", json={**body, "replace": True}))["state"] == "done"
    assert (guest / "seul.txt").read_text() == "changé"
    assert (guest / "seul.txt").stat().st_mode & 0o777 == 0o640

    wanted = [str(guest / "projet/-rf"), str(guest / "seul.txt")]
    task = _end(http, http.post(f"{url}/fetch", json={"paths": wanted, "folder": str(back)}))
    assert task["result"] == {"path": str(back / "-rf"), "files": 2, "verified": True}
    assert (back / "-rf").read_bytes() == data


@needs_agent
def test_a_damaged_or_cut_copy_leaves_the_old_file(
    real: tuple[TestClient, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    http, url = real
    guest = tmp_path / "guest"
    guest.mkdir()
    (guest / "a.txt").write_text("before")
    (tmp_path / "a.txt").write_text("after")
    write = guest_files.AgentFiles.write

    monkeypatch.setattr(patience, "PATIENCE_S", 0)

    def damaged(self: Any, path: str, blocks: Iterator[bytes], *_what: int) -> None:
        write(self, path, iter([b"".join(blocks)[:-1] + b"?"]))

    def cut(self: Any, *what: Any) -> None:
        write(self, *what)
        raise Conflict("guest.no_agent", "stopped")

    body = {"paths": [str(tmp_path / "a.txt")], "folder": str(guest), "replace": True}
    for way, expected in ((damaged, "guest.damaged"), (cut, "guest.no_agent")):
        monkeypatch.setattr(guest_files.AgentFiles, "write", way)
        task = _end(http, http.post(f"{url}/send", json=body))
        assert (task["state"], task["error_code"]) == ("failed", expected)
        assert (guest / "a.txt").read_text() == "before"
        # What may still serve stays, what cannot goes.
        assert len(list(guest.glob("a.txt.*.part"))) == (way is cut)


def test_names_and_folders_a_guest_cannot_take(
    lab: tuple[TestClient, Agent, str], tmp_path: Path
) -> None:
    http, agent, url = lab
    odd = tmp_path / "..\\..\\Windows\\x.dll"
    odd.write_text("x")
    windows = {"paths": [str(odd)], "folder": "C:\\Users"}
    assert code(http.post(f"{url}/send", json=windows)) == "guest.bad_name"
    # No folder is made without commands: said before anything is written.
    (tmp_path / "d").mkdir()
    folder = {"paths": [str(tmp_path / "d")], "folder": "/srv"}
    assert code(http.post(f"{url}/send", json=folder)) == "guest.no_folders"
    assert not agent.files


@needs_agent
def test_folders_come_back_whole(real: tuple[TestClient, str], tmp_path: Path) -> None:
    http, url = real
    guest, here = tmp_path / "guest", tmp_path / "here"
    (guest / "été/sous dossier/vide").mkdir(parents=True)
    here.mkdir()
    (guest / "été/a.txt").write_text("a")
    (guest / "été/sous dossier/l'aube.txt").write_text("b")
    (guest / "été/out").symlink_to("/etc")
    (guest / "seul.txt").write_text("c")
    body = {"paths": [str(guest / "été"), str(guest / "seul.txt")], "folder": str(here)}
    for name in ("été", "été (2)"):
        task = _end(http, http.post(f"{url}/fetch", json=body))
        assert task["result"] == {"path": str(here / name), "files": 3, "verified": True}
        # A link of the guest would lead somewhere else here.
        assert sorted(str(p.relative_to(here / name)) for p in (here / name).rglob("*")) == [
            "a.txt", "sous dossier", "sous dossier/l'aube.txt", "sous dossier/vide",
        ]  # fmt: skip
    assert not list(here.rglob("*.part"))


@pytest.mark.parametrize("below", ["/../../etc/x", "/a/../b", "/a//b", "/a\rb", "/."])
def test_a_guest_does_not_choose_where_its_files_go(below: str) -> None:
    with pytest.raises(ApiException) as refused:
        guest_files._parts_here("/srv", below)
    assert refused.value.code == "guest.bad_path"
    assert guest_files._parts_here("C:\\srv", "\\a\\b.txt") == ("a", "b.txt")


@needs_agent
@pytest.mark.parametrize("way", ["send", "fetch"])
def test_a_cut_copy_goes_on_where_it_was(
    real: tuple[TestClient, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, way: str
) -> None:
    http, url = real
    guest, here = tmp_path / "guest", tmp_path / "here"
    guest.mkdir()
    here.mkdir()
    source, target = (here, guest) if way == "send" else (guest, here)
    data = os.urandom(5 * guest_files.BLOCK + 777)
    (source / "a.bin").write_bytes(data)
    body = {"paths": [str(source / "a.bin")], "folder": str(target)}
    starts: list[int] = []
    write, read = guest_files.AgentFiles.write, guest_files.AgentFiles.read

    def cut(blocks: Iterator[bytes], at: int) -> Iterator[bytes]:
        starts.append(at)
        yield from itertools.islice(blocks, 3) if len(starts) == 1 else blocks
        if len(starts) == 1:
            raise Conflict("guest.no_agent", "stopped")

    def cut_write(self: Any, path: str, blocks: Iterator[bytes], at: int, size: int) -> None:
        write(self, path, cut(blocks, at), at, size)

    if way == "send":
        monkeypatch.setattr(guest_files.AgentFiles, "write", cut_write)
    else:
        monkeypatch.setattr(
            guest_files.AgentFiles, "read", lambda self, path, at=0: cut(read(self, path, at), at)
        )
    monkeypatch.setattr(patience, "PATIENCE_S", 0)
    task = _end(http, http.post(f"{url}/{way}", json=body))
    assert (task["state"], task["error_code"]) == ("failed", "guest.no_agent")
    assert not (target / "a.bin").exists()

    # Listed with the request that takes it up, which another one cannot use.
    (left,) = http.get("/api/copies/unfinished").json()
    assert (left["target"], left["path"], left["body"]["paths"]) == ("web", f"{url}/{way}",
                                                                     body["paths"])  # fmt: skip
    other = http.post(f"{url}/{way}?resume={left['id']}", json={**body, "folder": "/srv"})
    assert code(other) == "copy.not_found"
    task = _end(http, http.post(f"{left['path']}?resume={left['id']}", json=left["body"]))
    assert task["state"] == "done", (task["error_code"], task["error_detail"])
    assert task["result"]["verified"]
    # The last block sent may have holes: it goes again.
    assert starts == [0, (2 if way == "send" else 3) * guest_files.BLOCK]
    assert [(p.name, p.read_bytes() == data) for p in target.iterdir()] == [("a.bin", True)]
    assert http.get("/api/copies/unfinished").json() == []
    gone = http.post(f"{left['path']}?resume={left['id']}", json=left["body"])
    assert code(gone) == "copy.not_found"


@needs_agent
def test_a_part_that_differs_is_not_used(
    real: tuple[TestClient, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    http, url = real
    guest = tmp_path / "guest"
    guest.mkdir()
    data = os.urandom(3 * guest_files.BLOCK)
    (tmp_path / "a.bin").write_bytes(data)
    monkeypatch.setattr(guest_files, "_part_name", lambda name, *_what: f"{name}.part")
    (guest / "a.bin.part").write_bytes(b"x" + data[1 : 2 * guest_files.BLOCK + 9])
    body = {"paths": [str(tmp_path / "a.bin")], "folder": str(guest)}
    assert _end(http, http.post(f"{url}/send", json=body))["result"]["verified"]
    assert (guest / "a.bin").read_bytes() == data


def test_a_short_absence_is_waited_for(
    lab: tuple[TestClient, Agent, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    http, agent, url = lab
    monkeypatch.setattr(patience, "RETRY_S", 0.01)
    (tmp_path / "a.txt").write_text("a")
    write, cuts = guest_files.AgentFiles.write, [1]

    def cut(self: Any, *what: Any) -> None:
        if cuts:
            cuts.pop()
            raise Conflict("guest.no_agent", "it restarts")
        write(self, *what)

    monkeypatch.setattr(guest_files.AgentFiles, "write", cut)
    body = {"paths": [str(tmp_path / "a.txt")], "folder": "/srv"}
    assert _end(http, http.post(f"{url}/send", json=body))["state"] == "done"
    assert agent.files == {"/srv/a.txt": b"a"}
    assert unfinished.can_go_on() == []


@needs_agent
def test_a_file_fetched_before_the_cut_is_not_fetched_again(
    real: tuple[TestClient, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    http, url = real
    guest, here = tmp_path / "guest", tmp_path / "here"
    guest.mkdir()
    here.mkdir()
    for name in ("a.txt", "b.txt"):
        (guest / name).write_text(name)
    body = {"paths": [str(guest / "a.txt"), str(guest / "b.txt")], "folder": str(here)}
    asked: list[str] = []
    read = guest_files.AgentFiles.read

    def cut(self: Any, path: str, at: int = 0) -> Iterator[bytes]:
        asked.append(Path(path).name)
        if asked == ["a.txt", "b.txt"]:
            raise Conflict("guest.no_agent", "stopped")
        yield from read(self, path, at)

    monkeypatch.setattr(guest_files.AgentFiles, "read", cut)
    monkeypatch.setattr(patience, "PATIENCE_S", 0)
    assert _end(http, http.post(f"{url}/fetch", json=body))["state"] == "failed"
    (left,) = http.get("/api/copies/unfinished").json()
    task = _end(http, http.post(f"{left['path']}?resume={left['id']}", json=left["body"]))
    assert task["result"] == {"path": str(here / "a.txt"), "files": 2, "verified": True}
    assert asked == ["a.txt", "b.txt", "b.txt"]
    assert sorted(p.name for p in here.iterdir()) == ["a.txt", "b.txt"]
