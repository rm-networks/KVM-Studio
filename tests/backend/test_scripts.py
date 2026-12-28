"""Tools > Scripts: the library, and a script run in a guest.

The guest is this computer: its shell runs for real, in a folder of its own.
"""

from __future__ import annotations

import base64
import re
import subprocess
import threading
import time
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from kvmstudio.app import create_app
from kvmstudio.backend.errors import Conflict
from kvmstudio.config import Config
from kvmstudio.errors import ApiException
from kvmstudio.services import patience, scripts
from kvmstudio.services.scripts import Script, ScriptContent, Scripts, run_script, split_arguments
from kvmstudio.services.tasks import Cancelled, Task

from .conftest import TOKEN
from .fake_backend import FakeBackend
from .helpers import AUTH


class Here:
    """The calls of an agent, on this computer."""

    goes_on = True

    def __init__(self) -> None:
        self.ran: list[list[str]] = []

    def exists(self, path: str) -> bool:
        return Path(path).exists()

    def read(self, path: str, at: int = 0) -> Iterator[bytes]:
        yield Path(path).read_bytes()[at:]

    def write(
        self, path: str, blocks: Iterator[bytes], at: int = 0, size: int | None = None
    ) -> None:
        Path(path).write_bytes(b"".join(blocks))

    def run(self, command: Sequence[str]) -> tuple[int, str]:
        self.ran.append(list(command))
        done = subprocess.run(  # noqa: S603
            list(command), capture_output=True, text=True, check=False
        )
        return done.returncode, done.stdout


def _script(body: str, language: Any = "sh", timeout: int = 60) -> Script:
    return Script(id="0" * 32, name="test", language=language, body=body, timeout=timeout)


def _left() -> set[Path]:
    return set(Path("/tmp").glob(".kvm-studio-*"))  # noqa: S108


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(scripts, "_FASTEST", 0.02)
    monkeypatch.setattr(scripts, "_SLOWEST", 0.05)
    before = _left()
    yield
    assert _left() <= before  # nothing stays in the guest


def test_output_errors_and_exit_code_come_back() -> None:
    body = "echo one\necho two >&2\nprintf '%s|' \"$@\"\nexit 7\n"
    arguments = ["a b", "$(id)", "'; echo no", "é"]
    found = run_script(Here(), _script(body), arguments, Task("1", "script"))
    assert found == {
        "exit_code": 7,
        "output": "one\ntwo\na b|$(id)|'; echo no|é|",
        "cut": False,
    }


def test_a_long_output_keeps_its_end(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scripts, "MAX_OUTPUT", 1000)
    found = run_script(Here(), _script("seq 1 20000"), [], Task("1", "script"))
    assert found["cut"]
    assert found["output"].endswith("19999\n20000\n")


def test_cancelling_stops_what_it_started(tmp_path: Path) -> None:
    mark = tmp_path / "mark"
    task = Task("1", "script")
    raised: list[BaseException] = []

    def run() -> None:
        try:
            run_script(Here(), _script(f"(sleep 3; touch '{mark}') & echo begun; wait"), [], task)
        except BaseException as exc:
            raised.append(exc)

    thread = threading.Thread(target=run)
    thread.start()
    end = time.monotonic() + 10
    while "begun" not in task.result.get("output", "") and time.monotonic() < end:
        time.sleep(0.02)
    task.cancel.set()
    thread.join(10)
    assert isinstance(raised[0], Cancelled)
    assert task.result["output"] == "begun\n"
    time.sleep(3)  # what it started in the background is stopped with it
    assert not mark.exists()


def test_a_script_that_lasts_too_long_is_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    script = _script("sleep 30", timeout=5).model_copy(update={"timeout": 0})
    with pytest.raises(ApiException) as exc:
        run_script(Here(), script, [], Task("1", "script"))
    assert exc.value.code == "script.too_long"


class Busy(Here):
    """Its agent answers late now and then, once the script runs."""

    def __init__(self, misses: int) -> None:
        super().__init__()
        self.misses, self.asked = misses, 0

    def run(self, command: Sequence[str]) -> tuple[int, str]:
        if "base64" in command[2]:
            self.asked += 1
            if self.asked <= self.misses:
                raise Conflict("guest.no_agent", "timed out")
        return super().run(command)


def test_a_busy_guest_does_not_end_its_script(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(patience, "RETRY_S", 0.01)
    found = run_script(Busy(3), _script("sleep 0.2; echo done"), [], Task("1", "script"))
    assert (found["exit_code"], found["output"]) == (0, "done\n")


def test_a_guest_that_never_comes_back(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(patience, "PATIENCE_S", 0)
    with pytest.raises(Conflict) as exc:
        run_script(Busy(1000), _script("echo hidden"), [], Task("1", "script"))
    assert exc.value.code == "guest.no_agent"


def test_a_script_cut_by_a_restart_is_told() -> None:
    task = Task("1", "script")
    # After a restart its number belongs to nobody: this one is above the highest.
    body = 'echo begun; p="${0%/*}/pid"; r=$(cat "$p"); echo 4194305 > "$p"; kill -9 $r $$'
    with pytest.raises(ApiException) as exc:
        run_script(Here(), _script(body), [], task)
    assert exc.value.code == "script.interrupted"
    assert task.result["output"] == "begun\n"


def test_a_command_file_gets_its_arguments_as_typed() -> None:
    guest = WindowsGuest()
    run_script(guest, _script("echo %1", "cmd"), ["x & y", "C:\\end\\"], Task("1", "script"))
    line = next(s for s in guest.files["run.cmd"].decode().splitlines() if "script.cmd" in s)
    # Seen on Windows 10: with quotes around the path, cmd cut the line at the "&".
    assert re.search(r'^cmd\.exe /d /c C:\\\S+\\script\.cmd "x & y" "C:\\end\\" > ', line)


def test_a_guest_of_another_system_is_told() -> None:
    class Windows(Here):
        def run(self, command: Sequence[str]) -> tuple[int, str]:
            raise ApiException(404, "guest.no_file", "failed to execute child process")

    class Linux(Here):
        def run(self, command: Sequence[str]) -> tuple[int, str]:
            if command[0] == "powershell.exe":  # what Proxmox VE makes of it
                raise ApiException(409, "guest.agent_refused", "Broken pipe")
            return super().run(command)

    for guest, language in ((Windows(), "sh"), (Linux(), "powershell")):
        with pytest.raises(ApiException) as exc:
            run_script(guest, _script("1", language), [], Task("1", "script"))
        assert exc.value.code == "script.other_system"


class WindowsGuest(Here):
    """Answers as PowerShell would, and keeps what was written."""

    def __init__(self) -> None:
        super().__init__()
        self.files: dict[str, bytes] = {}
        self.said: list[str] = []

    def write(
        self, path: str, blocks: Iterator[bytes], at: int = 0, size: int | None = None
    ) -> None:
        self.files[path.rpartition("\\")[2]] = b"".join(blocks)

    def run(self, command: Sequence[str]) -> tuple[int, str]:
        text = base64.b64decode(command[-1]).decode("utf-16-le")
        self.said.append(text)
        if "Win32_Process" in text:
            return 0, "4242\r\n"
        if "ToBase64String" in text:
            at = int(re.findall(r"Seek\((\d+)", text)[0])
            data = "é ok\r\n".encode()[at:]
            return 0, f"3\r\n{base64.b64encode(data).decode()}\r\n"
        return 0, ""


def test_on_windows_no_argument_leaves_its_quotes() -> None:
    guest = WindowsGuest()
    arguments = ["a b", "50%PATH%", "x&calc", "C:\\end\\"]
    found = run_script(
        guest, _script("param($a)\n'é'", "powershell"), arguments, Task("1", "script")
    )
    assert (found["exit_code"], found["output"]) == (3, "é ok\n")
    assert guest.files["script.ps1"].startswith(b"\xef\xbb\xbf")
    line = guest.files["run.cmd"].decode()
    assert '"a b" "50%%PATH%%" "x&calc" "C:\\end\\\\"' in line
    assert any("Delete($d, $true)" in text for text in guest.said)


@pytest.mark.parametrize(
    ("text", "language", "expected"),
    [
        ("one 'two three' \"four\"", "sh", ["one", "two three", "four"]),
        (r"C:\Temp\x #1", "cmd", [r"C:\Temp\x", "#1"]),
        ("", "sh", []),
    ],
)
def test_arguments(text: str, language: Any, expected: list[str]) -> None:
    assert split_arguments(text, language) == expected


@pytest.mark.parametrize(
    ("text", "language"),
    [("'open", "sh"), ("a\x00b", "sh"), ("'say \"hi\"'", "cmd"), ("50%", "cmd")],
)
def test_arguments_refused(text: str, language: Any) -> None:
    with pytest.raises(ApiException) as exc:
        split_arguments(text, language)
    assert exc.value.code == "script.bad_arguments"


def test_the_library(tmp_path: Path) -> None:
    library = Scripts(tmp_path / "scripts")
    content = ScriptContent(name=" Updates ", language="bash", body="true")
    made = library.add(content)
    assert made.name == "Updates"
    path = tmp_path / "scripts" / f"{made.id}.json"
    assert path.stat().st_mode & 0o777 == 0o600
    library.change(made.id, content.model_copy(update={"body": "false"}))
    assert [s.body for s in library.all()] == ["false"]
    (tmp_path / "scripts" / "by-hand.json").write_text("{")
    assert len(library.all()) == 1
    for bad in ("../../etc/passwd", "x", made.id.upper() + "0"):
        with pytest.raises(ApiException) as exc:
            library.remove(bad)
        assert exc.value.status == 404
    library.remove(made.id)
    assert library.all() == []


def test_run_from_the_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    backend = FakeBackend()
    app = create_app(Config(), backend, TOKEN, mode="web")
    app.state.scripts = Scripts(tmp_path / "scripts")
    client = TestClient(app, base_url="http://127.0.0.1", headers=AUTH)
    made = client.post(
        "/api/scripts", json={"name": "Hello", "language": "sh", "body": 'echo "hello $1"'}
    ).json()
    run = f"/api/scripts/{made['id']}/run"
    nobody = {"where": "local", "vm": "00000000-0000-4000-8000-00000000dead"}
    assert client.post(run, json={"target": nobody}).status_code == 404
    unknown = {"where": "pve", "server": "x", "vm": "../1"}
    assert client.post(run, json={"target": unknown}).status_code == 404
    monkeypatch.setattr("kvmstudio.api.scripts._guest", lambda *_: ("web", Here()))
    task = client.post(run, json={"target": nobody, "arguments": "you"}).json()
    end = time.monotonic() + 10
    while task["state"] == "running" and time.monotonic() < end:
        time.sleep(0.05)
        task = client.get(f"/api/tasks/{task['id']}").json()
    assert (task["state"], task["target"]) == ("done", "Hello: web")
    assert task["result"] == {"exit_code": 0, "output": "hello you\n", "cut": False}
    assert client.get("/api/scripts/vms").json() == {"vms": [], "silent": []}
