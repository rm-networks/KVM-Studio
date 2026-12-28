"""The scripts of the person, and running one inside a VM (F-133).

A script runs in the guest through its agent, as the administrator there. It
is started apart from the agent and writes in a private folder of the guest:
its output is read while it goes on, it may last longer than a call of the
agent, and stopping it stops what it started.
"""

from __future__ import annotations

import base64
import binascii
import re
import secrets
import shlex
import subprocess
import time
import uuid as uuidlib
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

from ..backend.errors import BackendError
from ..config import config_dir
from ..errors import ApiException
from ..private_files import write_private
from .guest_files import GuestFiles, powershell, powershell_text
from .patience import Patience
from .tasks import Cancelled, Task

Language = Literal["sh", "bash", "python", "powershell", "cmd"]
WINDOWS: tuple[Language, ...] = ("powershell", "cmd")
MAX_BODY = 256 * 1024
MAX_SCRIPTS = 500
MAX_TIMEOUT_S = 24 * 3600
# What is kept of the output: the end says how it went.
MAX_OUTPUT = 512 * 1024
# Read at once: its base64 fits in one answer of every agent.
_PIECE = 24 * 1024
_FASTEST, _SLOWEST = 0.5, 5.0
_ID = re.compile(r"^[0-9a-f]{32}$")


class ScriptContent(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=500)
    language: Language
    body: str = Field(min_length=1, max_length=MAX_BODY)
    # Stopped after this long, in seconds.
    timeout: int = Field(default=600, ge=5, le=MAX_TIMEOUT_S)

    @field_validator("name")
    @classmethod
    def _printable(cls, value: str) -> str:
        value = value.strip()
        if not value or not value.isprintable():
            raise ValueError("invalid name")
        return value


class Script(ScriptContent):
    id: str


class Scripts:
    """One file each, that only this account may read: a script may hold a secret."""

    def __init__(self, folder: Path | None = None) -> None:
        self._folder = folder

    @property
    def folder(self) -> Path:
        return self._folder or config_dir() / "scripts"

    def _path(self, script_id: str) -> Path:
        if not _ID.match(script_id):
            raise ApiException(404, "script.not_found", f"no script {script_id[:40]}")
        return self.folder / f"{script_id}.json"

    def all(self) -> list[Script]:
        found = []
        for path in self.folder.glob("*.json"):
            try:
                found.append(Script.model_validate_json(path.read_bytes()))
            except (OSError, ValidationError):
                continue  # edited by hand: left alone, and not shown
        return sorted(found, key=lambda s: (s.name.lower(), s.id))

    def get(self, script_id: str) -> Script:
        try:
            return Script.model_validate_json(self._path(script_id).read_bytes())
        except FileNotFoundError as exc:
            raise ApiException(404, "script.not_found", f"no script {script_id}") from exc
        except ValidationError as exc:
            raise ApiException(409, "script.damaged", str(self._path(script_id))) from exc

    def add(self, content: ScriptContent) -> Script:
        if len(self.all()) >= MAX_SCRIPTS:
            raise ApiException(409, "script.too_many", str(MAX_SCRIPTS))
        return self._save(Script(id=uuidlib.uuid4().hex, **content.model_dump()))

    def change(self, script_id: str, content: ScriptContent) -> Script:
        self.get(script_id)
        return self._save(Script(id=script_id, **content.model_dump()))

    def remove(self, script_id: str) -> None:
        self.get(script_id)
        self._path(script_id).unlink(missing_ok=True)

    def _save(self, script: Script) -> Script:
        write_private(self._path(script.id), script.model_dump_json(indent=2).encode())
        return script


def split_arguments(text: str, language: Language) -> list[str]:
    """As a command line, quotes included; a backslash is only a backslash."""
    reader = shlex.shlex(text, posix=True, punctuation_chars=False)
    reader.whitespace_split, reader.escape, reader.commenters = True, "", ""
    try:
        found = list(reader)
    except ValueError as exc:
        raise ApiException(422, "script.bad_arguments", str(exc)) from exc
    if any(not c.isprintable() for argument in found for c in argument):
        raise ApiException(422, "script.bad_arguments", "control character")
    # cmd has no safe way to write a quote inside quotes, nor a percent sign for its own files.
    refused = {"cmd": '"%', "powershell": '"'}.get(language, "")
    for character in refused:
        if any(character in argument for argument in found):
            raise ApiException(422, "script.bad_arguments", character)
    return found


# In the guest. The folder is made by the guest itself, for its account only.
_MAKE = 'umask 077; d=$(mktemp -d /tmp/.kvm-studio-XXXXXXXXXX) && printf %s "$d"'
_RUNNER = (
    'cd / || exit 1; d=$1; shift; echo $$ > "$d/pid"; '
    '"$@" > "$d/out" 2>&1 < /dev/null; echo $? > "$d/code.new"; mv "$d/code.new" "$d/code"'
)
_START = (
    "if command -v setsid > /dev/null 2>&1; then "
    'setsid /bin/sh -c "$@" > /dev/null 2>&1 < /dev/null & '
    'else /bin/sh -c "$@" > /dev/null 2>&1 < /dev/null & fi'
)
# "gone": it ended without a word, killed or with a restart of the guest. Whether it is still
# there is looked at first: it writes its code before it ends.
_READ = (
    'p=$(cat "$1/pid" 2> /dev/null); s=-; '
    '{ [ -d "$1" ] && { [ -z "$p" ] || kill -0 "$p" 2> /dev/null; }; } || s=gone; '
    'cat "$1/code" 2> /dev/null || echo $s; '
    '[ -f "$1/out" ] && tail -c "+$2" "$1/out" | head -c "$3" | base64'
)
_STOP = (
    'p=$(cat "$1/pid" 2> /dev/null) || exit 0; '
    # "-s": dash takes the "--" of "kill -TERM -- -5" for a process.
    'kill -s TERM -- "-$p" 2> /dev/null || kill -s TERM "$p" 2> /dev/null; sleep 1; '
    'kill -s KILL -- "-$p" 2> /dev/null; exit 0'
)
_CLEAN = 'case $1 in /tmp/.kvm-studio-*) rm -rf -- "$1" ;; esac'
_INTERPRETERS: dict[Language, list[str]] = {
    "sh": ["/bin/sh"],
    "bash": ["/usr/bin/env", "bash"],
    "python": ["/usr/bin/env", "python3"],
    "powershell": [
        "powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
    ],
    "cmd": ["cmd.exe", "/d", "/c"],
}  # fmt: skip
_FOLDER = re.compile(r"/tmp/\.kvm-studio-\w+")  # noqa: S108


class _Unix:
    """A run on Linux, or on another system with a shell."""

    def __init__(self, guest: GuestFiles) -> None:
        self._guest = guest
        code, said = guest.run(["/bin/sh", "-c", _MAKE])
        if code or not _FOLDER.fullmatch(said.strip()):
            raise ApiException(409, "guest.agent_refused", said[:200] or f"exit code {code}")
        self.folder = said.strip()

    def _do(self, script: str, *arguments: str) -> tuple[int, str]:
        return self._guest.run(["/bin/sh", "-c", script, "sh", *arguments])

    def start(self, script: Script, arguments: list[str]) -> None:
        path = f"{self.folder}/script"
        body = script.body.replace("\r\n", "\n").encode()
        self._guest.write(path, iter([body]))
        command = [*_INTERPRETERS[script.language], path, *arguments]
        code, said = self._do(_START, _RUNNER, "sh", self.folder, *command)
        if code:
            raise ApiException(409, "guest.agent_refused", said[:200] or f"exit code {code}")

    def read(self, at: int) -> tuple[int | None, bytes]:
        """The exit code once it is over, and what it wrote from there."""
        _code, said = self._do(_READ, self.folder, str(at + 1), str(_PIECE))
        return _answer(said)

    def stop(self) -> None:
        self._do(_STOP, self.folder)

    def clean(self) -> None:
        self._do(_CLEAN, self.folder)


class _Windows:
    def __init__(self, guest: GuestFiles) -> None:
        self._guest, self._pid = guest, 0
        self.folder = f"C:\\Windows\\Temp\\kvm-studio-{secrets.token_hex(12)}"
        self._do("$null = [IO.Directory]::CreateDirectory($d)")

    def _do(self, script: str) -> str:
        head = f"$ErrorActionPreference = 'Stop'; $d = {powershell_text(self.folder)}; "
        code, said = self._guest.run(powershell(head + script))
        if code:
            raise ApiException(409, "guest.agent_refused", said[:200] or f"exit code {code}")
        return said

    def start(self, script: Script, arguments: list[str]) -> None:
        name = "script.ps1" if script.language == "powershell" else "script.cmd"
        lines = "\r\n".join(script.body.splitlines()) + "\r\n"
        # Windows PowerShell only takes a file for UTF-8 when it says so.
        mark = b"\xef\xbb\xbf" if script.language == "powershell" else b""
        self._guest.write(f"{self.folder}\\{name}", iter([mark + lines.encode()]))
        given = "".join(f" {_quoted(a, script.language)}" for a in arguments)
        program = subprocess.list2cmdline(_INTERPRETERS[script.language])
        runner = (
            "@echo off\r\nchcp 65001 >nul\r\ncd /d %SystemRoot%\r\n"
            # No quotes around the path, which has no space: cmd would take off the wrong ones.
            f'{program} {self.folder}\\{name}{given} > "{self.folder}\\out" 2>&1 < nul\r\n'
            f'>"{self.folder}\\code.new" echo %errorlevel%\r\n'
            f'move /y "{self.folder}\\code.new" "{self.folder}\\code" >nul\r\n'
        )
        self._guest.write(f"{self.folder}\\run.cmd", iter([runner.encode()]))
        # Through WMI: a process of its own, that the agent does not wait for.
        said = self._do(
            "$r = ([wmiclass]'Win32_Process').Create("
            "'cmd.exe /d /c \"' + $d + '\\run.cmd\"'); "
            "if ($r.ReturnValue) { throw $r.ReturnValue }; $r.ProcessId"
        )
        self._pid = int(said) if said.strip().isdigit() else 0

    def read(self, at: int) -> tuple[int | None, bytes]:
        said = self._do(
            f"$p = {self._pid}; "
            "$s = if ($p -and -not (Get-Process -Id $p -ErrorAction SilentlyContinue)) { 'gone' }"
            " else { '-' }; "
            'if (Test-Path -LiteralPath "$d\\code") { [IO.File]::ReadAllText("$d\\code").Trim() }'
            " else { $s }; "
            'if (Test-Path -LiteralPath "$d\\out") { '
            "$f = [IO.File]::Open(\"$d\\out\", 'Open', 'Read', 'ReadWrite,Delete'); "
            f"try {{ $null = $f.Seek({at}, 'Begin'); $b = New-Object byte[] {_PIECE}; "
            "$n = $f.Read($b, 0, $b.Length); [Convert]::ToBase64String($b, 0, $n) } "
            "finally { $f.Close() } }"
        )
        return _answer(said)

    def stop(self) -> None:
        if self._pid:
            self._do(
                "$ErrorActionPreference = 'Continue'; "
                f"$null = taskkill /T /F /PID {self._pid} 2>&1; exit 0"
            )

    def clean(self) -> None:
        self._do("[IO.Directory]::Delete($d, $true)")


def _quoted(argument: str, language: Language) -> str:
    """For a batch file: nothing is special between quotes but the percent sign."""
    # A program reads a backslash before the last quote as an escape; cmd does not.
    tail = 0 if language == "cmd" else len(argument) - len(argument.rstrip("\\"))
    return '"' + argument.replace("%", "%%") + "\\" * tail + '"'


def _answer(said: str) -> tuple[int | None, bytes]:
    code, _, data = said.replace("\r", "").partition("\n")
    try:
        piece = base64.b64decode("".join(data.split()), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ApiException(409, "guest.agent_refused", "unreadable output") from exc
    code = code.strip()
    if code == "gone" and not piece:
        raise ApiException(409, "script.interrupted", "ended without an exit code")
    return (int(code) if re.fullmatch(r"-?\d+", code) else None), piece


def _begin(guest: GuestFiles, script: Script) -> _Unix | _Windows:
    try:
        return _Windows(guest) if script.language in WINDOWS else _Unix(guest)
    except ApiException as exc:
        if exc.code == "guest.no_file" or (
            exc.code == "guest.agent_refused" and _other(guest, script)
        ):
            raise ApiException(409, "script.other_system", script.language) from exc
        raise


def _other(guest: GuestFiles, script: Script) -> bool:
    """Whether the programs of the other kind of system start there."""
    nothing = ["/bin/sh", "-c", "exit 0"] if script.language in WINDOWS else powershell("exit 0")
    try:
        return guest.run(nothing)[0] == 0
    except ApiException:
        return False


def run_script(
    guest: GuestFiles, script: Script, arguments: list[str], task: Task
) -> dict[str, Any]:
    """Runs it to its end. The task has its output meanwhile; cancelling stops it."""
    run = _begin(guest, script)
    kept, seen = b"", 0
    ended = False

    def result(code: int | None) -> dict[str, Any]:
        text = kept.decode("utf-8", errors="replace").replace("\r\n", "\n")
        return {"exit_code": code, "output": text, "cut": seen > len(kept)}

    try:
        run.start(script, arguments)
        end = time.monotonic() + script.timeout
        pause = _FASTEST
        patience = Patience(task)
        while True:
            try:
                code, piece = run.read(seen)
            except BackendError as exc:
                # A very busy guest answers late: its script goes on meanwhile.
                patience.wait(exc)
                continue
            patience.went_on()
            seen += len(piece)
            kept = (kept + piece)[-MAX_OUTPUT:]
            task.result = result(None)
            task.report(0.0)
            if code is not None and not piece:
                ended = True
                return result(code)
            if time.monotonic() > end:
                raise ApiException(409, "script.too_long", f"{script.timeout} s")
            if piece:
                pause = _FASTEST
                continue
            time.sleep(pause)
            pause = min(pause * 1.4, _SLOWEST)
    finally:
        _put_away(run, stop=not ended)


def _put_away(run: _Unix | _Windows, *, stop: bool) -> None:
    """Best effort: the guest may have restarted, which a script is free to ask for."""
    for step in ([run.stop] if stop else []) + [run.clean]:
        try:
            step()
        except (BackendError, Cancelled):
            continue
