"""Files copied between this computer and the system of a running VM.

The QEMU guest agent reads and writes them inside the guest, so nothing goes
over its network and nothing is shared for good. It works as the
administrator of the guest: a file sent belongs to it.

Where the agent may also start commands, folders are made, a file only takes
its place once complete, and what arrived is compared with what was sent.
Some systems forbid it: single files still go, and the result says that they
were not compared.

A file that is cut stays beside its place, as "name.xxxxxxxx.part", and the same
copy goes on from it once its beginning has been compared.
"""

from __future__ import annotations

import base64
import contextlib
import functools
import hashlib
import os
import re
import secrets
import shutil
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, Protocol

from ..backend.errors import BackendError
from ..errors import ApiException
from ..names import is_file_name
from .patience import Patience, is_lost
from .tasks import Task

# What one message to the agent may carry: it fails to read larger ones.
PIECE = 48 * 1024
BLOCK = 21 * PIECE
# Room left on the disk of this computer, whatever the guest pretends to send.
KEEP_FREE = 512 * 1024 * 1024
# A folder with more files goes faster as an archive.
MAX_FILES = 5000
# Paths given to one command: Windows takes short command lines only.
BATCH = 20
COMMAND_TIMEOUT = 600.0
_WINDOWS_PATH = re.compile(r"^[A-Za-z]:[\\/]")
_NOT_ON_WINDOWS = re.compile(r'[<>:"/\\|?*]|[. ]$')

# A command of the agent and its arguments; its answer, or an error of the API.
Ask = Callable[[str, dict[str, Any]], Any]


class GuestFiles(Protocol):
    # Whether a file that was cut can be written from where it stopped.
    goes_on: bool

    def exists(self, path: str) -> bool: ...

    def read(self, path: str, at: int = 0) -> Iterator[bytes]: ...

    def write(
        self, path: str, blocks: Iterator[bytes], at: int = 0, size: int | None = None
    ) -> None:
        """Replaces the file, or what follows this many bytes of it; size: how many come."""

    def run(self, command: Sequence[str]) -> tuple[int, str]:
        """A command of the guest, to its end: its exit code and what it wrote."""


def is_guest_path(path: str) -> bool:
    if any(ord(c) < 32 for c in path) or len(path) > 1024:
        return False
    return path.startswith("/") or bool(_WINDOWS_PATH.match(path))


def refusal(detail: str) -> ApiException:
    """What the agent said, turned into something to act on."""
    text = detail.lower()
    if "disabled" in text or "not allowed" in text or "has not been found" in text:
        return ApiException(409, "guest.files_disabled", detail)
    if any(s in text for s in ("no such file", "cannot find", "failed to open file")):
        return ApiException(404, "guest.no_file", detail)
    return ApiException(409, "guest.agent_refused", detail)


class AgentFiles:
    """Through the agent itself, for the VMs of this computer."""

    goes_on = True

    def __init__(self, ask: Ask) -> None:
        self._ask = ask

    def exists(self, path: str) -> bool:
        try:
            handle = self._ask("guest-file-open", {"path": path, "mode": "rb"})
        except ApiException as exc:
            if exc.code == "guest.no_file":
                return False
            raise
        self._ask("guest-file-close", {"handle": handle})
        return True

    def _seek(self, handle: Any, at: int) -> None:
        if at:
            self._ask("guest-file-seek", {"handle": handle, "offset": at, "whence": 0})

    def read(self, path: str, at: int = 0) -> Iterator[bytes]:
        handle = self._ask("guest-file-open", {"path": path, "mode": "rb"})
        try:
            self._seek(handle, at)
            while True:
                answer = self._ask("guest-file-read", {"handle": handle, "count": BLOCK})
                if answer.get("count"):
                    yield base64.b64decode(answer["buf-b64"], validate=True)
                if answer.get("eof") or not answer.get("count"):
                    return
        finally:
            self._ask("guest-file-close", {"handle": handle})

    def write(
        self, path: str, blocks: Iterator[bytes], at: int = 0, size: int | None = None
    ) -> None:
        mode = "r+b" if at else "wb"
        handle = self._ask("guest-file-open", {"path": path, "mode": mode})
        try:
            self._seek(handle, at)
            for block in blocks:
                while block:
                    answer = self._ask(
                        "guest-file-write",
                        {"handle": handle, "buf-b64": base64.b64encode(block[:PIECE]).decode()},
                    )
                    if not answer["count"]:
                        raise ApiException(409, "guest.agent_refused", f"{path}: nothing written")
                    block = block[answer["count"] :]
            self._ask("guest-file-flush", {"handle": handle})
        finally:
            self._ask("guest-file-close", {"handle": handle})

    def run(self, command: Sequence[str]) -> tuple[int, str]:
        program, *arguments = command
        started = self._ask(
            "guest-exec", {"path": program, "arg": arguments, "capture-output": True}
        )
        for _ in patience():
            state = self._ask("guest-exec-status", {"pid": started["pid"]})
            if state.get("exited"):
                said = base64.b64decode(state.get("out-data") or "")
                return int(state.get("exitcode", -1)), said.decode(errors="replace")
        raise ApiException(504, "guest.agent_refused", f"{program}: the guest does not answer")


def patience() -> Iterator[None]:
    """Asks often at first, then less, as long as a command may take."""
    pause, end = 0.02, time.monotonic() + COMMAND_TIMEOUT
    while time.monotonic() < end:
        yield
        time.sleep(pause)
        pause = min(pause * 1.5, 1.0)


def powershell(script: str) -> list[str]:
    encoded = base64.b64encode(script.encode("utf-16-le")).decode()
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]


def powershell_text(value: str) -> str:
    """A string PowerShell takes as it is: typographic quotes would end it too."""
    return "'" + re.sub("(['\u2018\u2019\u201a\u201b])", r"\1\1", value) + "'"


# Without Get-FileHash: old systems lack it, and its module does not always load.
_WINDOWS_SHA256 = (
    "$f = [IO.File]::OpenRead($p[0]); "
    "try { $sum = [BitConverter]::ToString("
    "[Security.Cryptography.SHA256]::Create().ComputeHash($f)).Replace('-', '') } "
    "finally { $f.Close() }; "
)


# The first $p[1] bytes of a file: its digest, or nothing when it is shorter.
_WINDOWS_FIRST = (
    "$f = [IO.File]::OpenRead($p[0]); try { $left = [int64]$p[1]; "
    "if ($f.Length -lt $left) { exit 1 }; "
    "$h = [Security.Cryptography.SHA256]::Create(); $b = New-Object byte[] 1048576; "
    "while ($left -gt 0) { $n = $f.Read($b, 0, [Math]::Min($b.Length, $left)); "
    "if ($n -le 0) { exit 1 }; $null = $h.TransformBlock($b, 0, $n, $b, 0); $left -= $n }; "
    "$null = $h.TransformFinalBlock($b, 0, 0); "
    "[BitConverter]::ToString($h.Hash).Replace('-', '') } finally { $f.Close() }"
)


# What a folder holds, links aside: "d" or "f", then the path under it. Encoded,
# since the letters a server passes on are not always those of the guest.
_FOLDER = (
    'cd -- "$1" && folders=$(find . -type d) && files=$(find . -type f) || exit 1; '
    '{ printf "%s\\n" "$folders" | sed "s/^\\./d/"; '
    'printf "%s\\n" "$files" | sed "s/^\\./f/"; } | base64'
)
_WINDOWS_FOLDER = (
    "$r = $p[0].TrimEnd('\\'); $all = New-Object Text.StringBuilder; "
    "$left = New-Object Collections.Stack; $left.Push(''); "
    'while ($left.Count) { $at = $left.Pop(); $null = $all.Append("d$at`n"); '
    'foreach ($i in (New-Object IO.DirectoryInfo "$r$at\\").GetFileSystemInfos()) { '
    "if ($i.Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)) { continue }; "
    "$name = $at + '\\' + $i.Name; "
    "if ($i -is [IO.DirectoryInfo]) { $left.Push($name) } "
    'else { $null = $all.Append("f$name`n") } } }; '
    "[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($all.ToString()))"
)


class Guest:
    """The small commands a copy needs in the guest, for its kind of system."""

    def __init__(self, files: GuestFiles, windows: bool) -> None:
        self._files, self._windows = files, windows

    @functools.cached_property
    def runs(self) -> bool:
        """Whether the agent may start commands."""
        try:
            return self._run("exit 0", "exit 0")[0] == 0
        except ApiException as exc:
            if exc.code in ("guest.files_disabled", "guest.agent_refused", "guest.no_file"):
                return False
            raise

    def _run(self, shell: str, script: str, paths: Sequence[str] = ()) -> tuple[int, str]:
        """shell has the paths in "$@"; script has them in $p."""
        if self._windows:
            given = ",".join(powershell_text(p) for p in paths)
            head = f"$ErrorActionPreference = 'Stop'; $p = @({given}); "
            return self._files.run(powershell(head + script))
        return self._files.run(["/bin/sh", "-c", shell, "sh", *paths])

    def _do(self, shell: str, script: str, paths: Sequence[str]) -> None:
        code, _said = self._run(shell, script, paths)
        if code:
            raise ApiException(409, "guest.agent_refused", f"{paths[-1]}: exit code {code}")

    def exists(self, path: str) -> bool:
        if not self.runs:
            return self._files.exists(path)
        test = "if (Test-Path -LiteralPath $p[0]) { exit 0 } else { exit 1 }"
        return self._run('[ -e "$1" ] || [ -L "$1" ]', test, [path])[0] == 0

    def folders_among(self, paths: Sequence[str]) -> set[str]:
        found: set[str] = set()
        for at in range(0, len(paths), BATCH):
            some = paths[at : at + BATCH]
            script = "foreach ($f in $p) { [int][IO.Directory]::Exists($f) }"
            shell = 'for f; do if [ -d "$f" ]; then echo 1; else echo 0; fi; done'
            _code, said = self._run(shell, script, some)
            found.update(p for p, is_folder in zip(some, said.split(), strict=False)
                         if is_folder == "1")  # fmt: skip
        return found

    def inside(self, folder: str) -> tuple[list[str], list[str]]:
        """The folders and the files under a folder, from there: /a/b or \\a\\b."""
        code, said = self._run(_FOLDER, _WINDOWS_FOLDER, [folder])
        if code:
            raise ApiException(409, "guest.agent_refused", f"{folder}: exit code {code}")
        lines = base64.b64decode(said).decode(errors="replace").split("\n")
        return (
            [line[1:] for line in lines if len(line) > 1 and line[0] == "d"],
            [line[1:] for line in lines if len(line) > 1 and line[0] == "f"],
        )

    def make_folders(self, paths: Sequence[str]) -> None:
        for at in range(0, len(paths), BATCH):
            make = "foreach ($f in $p) { $null = [IO.Directory]::CreateDirectory($f) }"
            self._do('mkdir -p -- "$@"', make, paths[at : at + BATCH])

    def finish(self, part: str, path: str, digest: str) -> bool:
        """A complete file takes its name; one it replaces keeps its owner and rights.

        Whether it was compared: a few systems have nothing to do it with.
        """
        code, _said = self._run(
            "command -v sha256sum >/dev/null; known=$?; "
            'if [ $known = 0 ]; then sum=$(sha256sum < "$1"); '
            '[ "${sum%% *}" = "$3" ] || exit 3; fi; '
            'if [ -e "$2" ]; then cat -- "$1" > "$2" && rm -f -- "$1"; '
            'else mv -- "$1" "$2"; fi || exit 5; [ $known = 0 ] || exit 4',
            _WINDOWS_SHA256 + "if ($sum -ne $p[2]) { exit 3 }; "
            "[IO.File]::Copy($p[0], $p[1], $true); [IO.File]::Delete($p[0])",
            [part, path, digest],
        )
        if code == 3:
            raise ApiException(409, "guest.damaged", path)
        if code not in (0, 4):
            raise ApiException(409, "guest.agent_refused", f"{path}: exit code {code}")
        return code == 0

    def empty(self, path: str) -> None:
        self._do(': > "$1"', "[IO.File]::WriteAllBytes($p[0], [byte[]]@())", [path])

    def make_alias(self, path: str) -> str:
        """Another path to a file, in plain letters; remove it after use."""
        if self._windows:
            alias = f"C:\\Windows\\Temp\\kvm-studio-{secrets.token_hex(8)}"
        else:
            alias = f"/tmp/.kvm-studio-{secrets.token_hex(8)}"  # noqa: S108
        self._do('ln -s -- "$1" "$2"', "[IO.File]::Copy($p[0], $p[1])", [path, alias])
        return alias

    def remove(self, path: str) -> None:
        with contextlib.suppress(ApiException):  # best effort, after a failure
            self._run('rm -f -- "$1"', "[IO.File]::Delete($p[0])", [path])

    def sha256(self, path: str) -> str:
        """Empty when the guest has nothing to work it out with."""
        script = _WINDOWS_SHA256 + "$sum"
        code, said = self._run('sha256sum < "$1"', script, [path])
        return said.partition(" ")[0].strip().lower() if code == 0 else ""

    def size(self, path: str) -> int:
        """Of a plain file; 0 when there is none."""
        code, said = self._run(
            '[ -f "$1" ] && [ ! -L "$1" ] && wc -c < "$1"',
            "$i = New-Object IO.FileInfo($p[0]); "
            "if (-not $i.Exists -or $i.Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)) "
            "{ exit 1 }; $i.Length",
            [path],
        )
        return int(said) if code == 0 and said.strip().isdigit() else 0

    def begins_with(self, path: str, count: int, digest: str) -> bool:
        """Whether the first bytes of a file are those."""
        code, said = self._run(
            '[ "$(wc -c < "$1")" -ge "$2" ] && head -c "$2" -- "$1" | sha256sum',
            _WINDOWS_FIRST,
            [path, str(count)],
        )
        return code == 0 and said.partition(" ")[0].strip().lower() == digest


@dataclass(frozen=True, slots=True)
class _Sent:
    source: Path
    path: str
    size: int


def _inside(folder: str, *names: str) -> str:
    mark = "/" if folder.startswith("/") else "\\"
    return mark.join((folder.rstrip("/\\"), *names))


def _checked_name(name: str, windows: bool) -> str:
    """A name of this computer that the guest can also give to a file."""
    if any(ord(c) < 32 for c in name) or (windows and _NOT_ON_WINDOWS.search(name)):
        raise ApiException(422, "guest.bad_name", name)
    return name


def _listed(source: Path, folder: str, windows: bool) -> tuple[list[_Sent], list[str]]:
    """The files of a source, and the folders to make for them. Links are not followed."""

    def there(path: Path) -> str:
        names = path.relative_to(source.parent).parts
        return _inside(folder, *(_checked_name(n, windows) for n in names))

    if source.is_file():
        return [_Sent(source, there(source), source.stat().st_size)], []
    if not source.is_dir():
        raise ApiException(404, "files.no_file", f"{source} is not a file")
    files, folders = [], []
    for root, _folders, names in os.walk(source, onerror=_raise):
        folders.append(there(Path(root)))
        for name in sorted(names):
            path = Path(root) / name
            if path.is_symlink() or not path.is_file():
                continue
            files.append(_Sent(path, there(path), path.stat().st_size))
            if len(files) > MAX_FILES:
                raise ApiException(422, "guest.too_many_files", str(source))
    return files, folders


def _raise(exc: OSError) -> None:
    raise ApiException(403, "files.not_readable", str(exc)) from exc


def prepare_send(
    files: GuestFiles, sources: Sequence[Path], folder: str, *, replace: bool, vm: str
) -> Callable[[Task], dict[str, Any]]:
    """Check a copy to the guest now; the returned job does it."""
    if not is_guest_path(folder):
        raise ApiException(422, "guest.bad_path", f"not a full path of the guest: {folder}")
    windows = not folder.startswith("/")
    plan: list[_Sent] = []
    folders: list[str] = []
    for source in sources:
        if not source.is_absolute():
            raise ApiException(422, "files.no_file", f"{source} is not a full path")
        found, needed = _listed(source, folder, windows)
        plan += found
        folders += needed
    guest = Guest(files, windows)
    if folders and not guest.runs:
        raise ApiException(409, "guest.no_folders", "the agent may not start commands")
    if not replace:
        for source in sources:
            path = _inside(folder, source.name)
            if guest.exists(path):
                raise ApiException(409, "guest.file_exists", path)

    def job(task: Task) -> dict[str, Any]:
        total, before, verified = sum(f.size for f in plan) or 1, 0, guest.runs
        guest.make_folders(folders)
        for number, item in enumerate(plan, 1):
            step = _step(item.source.name, number, len(plan))
            verified &= _insist(
                task, functools.partial(_send, files, guest, task, item, before, total, step, vm)
            )
            before += item.size
        return {
            "path": _inside(folder, sources[0].name),
            "files": len(plan),
            "verified": verified,
        }

    return job


def _step(name: str, number: int, count: int) -> str:
    return name if count == 1 else f"{name} ({number}/{count})"


def _insist(task: Task, copy: Callable[[Patience], bool]) -> bool:
    """Goes on by itself when the guest or its server is only away for a moment."""
    patience = Patience(task)
    while True:
        try:
            return copy(patience)
        except BackendError as exc:
            patience.wait(exc)


def _part_name(name: str, *what: object) -> str:
    """The same for the same copy: this is how it is found again."""
    key = hashlib.sha256("\0".join(map(str, what)).encode()).hexdigest()[:8]
    return f"{name}.{key}.part"


def _digest_of(stream: IO[bytes], count: int) -> hashlib._Hash:
    """Of the first bytes of a file, which is left right after them."""
    digest = hashlib.sha256()
    while count > 0 and (block := stream.read(min(count, BLOCK))):
        digest.update(block)
        count -= len(block)
    return digest


def _send(
    files: GuestFiles,
    guest: Guest,
    task: Task,
    item: _Sent,
    before: int,
    total: int,
    step: str,
    vm: str,
    patience: Patience,
) -> bool:
    """One file to its place; whether it was compared."""
    changed = item.source.stat().st_mtime_ns
    target = _part_name(item.path, vm, item.source, item.size, changed)
    if not guest.runs:
        target = item.path
    with item.source.open("rb") as stream:
        held = 0
        if guest.runs and files.goes_on and item.size > BLOCK:
            # The last block may have holes: its pieces do not arrive in order.
            held = (guest.size(target) - 1) // BLOCK * BLOCK
        digest = _digest_of(stream, held)
        if held > 0 and not guest.begins_with(target, held, digest.hexdigest()):
            held, digest = 0, hashlib.sha256()
        held = max(0, held)
        stream.seek(held)
        done = before + held

        def blocks() -> Iterator[bytes]:
            nonlocal done
            while block := stream.read(BLOCK):
                task.measure("sending", done, total)
                task.report(done / total, step)
                digest.update(block)
                yield block
                patience.went_on()
                done += len(block)

        try:
            files.write(target, blocks(), held, item.size - held)
            if not guest.runs:
                return False
            task.report(min(1.0, done / total), step)
            return guest.finish(target, item.path, digest.hexdigest())
        except BaseException as exc:
            if guest.runs and not is_lost(exc):
                guest.remove(target)
            raise


def _free_name(folder: Path, name: str) -> Path:
    stem, dot, suffix = name.partition(".") if not name.startswith(".") else (name, "", "")
    number, target = 1, folder / name
    while target.exists():
        number += 1
        target = folder / f"{stem} ({number}){dot}{suffix}"
    return target


def _name_here(path: str) -> str:
    """The guest chose this name, not the person: only a plain file name is taken."""
    if not is_guest_path(path):
        raise ApiException(422, "guest.bad_path", f"not a full path of the guest: {path}")
    name = re.split(r"[\\/]" if _WINDOWS_PATH.match(path) else "/", path)[-1]
    return _plain(name, path)


def _plain(name: str, path: str) -> str:
    plain = name not in ("", ".", "..") and len(name.encode()) <= 200 and "\x7f" not in name
    if not plain or "/" in name or (sys.platform == "win32" and not is_file_name(name)):
        raise ApiException(422, "guest.bad_path", f"not the name of a file: {path}")
    return name


def _parts_here(folder: str, below: str) -> tuple[str, ...]:
    """The names of a path under a folder of the guest, each one checked."""
    if any(ord(c) < 32 for c in below):
        raise ApiException(422, "guest.bad_path", f"not the name of a file: {folder}{below!r}")
    names = re.split(r"[\\/]" if _WINDOWS_PATH.match(folder) else "/", below)[1:]
    return tuple(_plain(name, folder + below) for name in names)


def prepare_fetch(
    files: GuestFiles, paths: Sequence[str], folder: Path, *, vm: str
) -> Callable[[Task], dict[str, Any]]:
    """Check a copy from the guest now; the returned job does it."""
    if not folder.is_absolute() or not folder.is_dir():
        raise ApiException(404, "files.no_folder", f"{folder} is not a folder")
    names = {path: _name_here(path) for path in paths}
    guest = Guest(files, not paths[0].startswith("/"))
    trees = guest.folders_among(paths) if guest.runs else set()
    # Each file with the folder that was asked for, if any, and its place under it.
    plan: list[tuple[str, str, tuple[str, ...]]] = []
    folders: dict[str, list[tuple[str, ...]]] = {}
    for path in names:
        if path not in trees:
            if not files.exists(path):
                raise ApiException(404, "guest.no_file", path)
            plan.append((path, "", ()))
            continue
        below, found = guest.inside(path)
        if len(plan) + len(found) > MAX_FILES:
            raise ApiException(422, "guest.too_many_files", path)
        folders[path] = [_parts_here(path, name) for name in below]
        plan += [(path.rstrip("/\\") + f, path, _parts_here(path, f)) for f in found]

    def job(task: Task) -> dict[str, Any]:
        # Those that were in place when the copy was cut: path in the guest, path here.
        there: dict[str, str] = task.leftovers.done.get("fetched", {})
        verified, before = guest.runs and task.leftovers.done.get("verified", True), 0
        for tree, below in folders.items():
            root = Path(there.get(tree) or _free_name(folder, names[tree]))
            for parts in [(), *below]:
                root.joinpath(*parts).mkdir(parents=True, exist_ok=True)
            there[tree] = str(root)
        task.leftovers.mark(fetched=there, verified=verified)
        for number, (path, tree, parts) in enumerate(plan, 1):
            if path in there and Path(there[path]).is_file():
                continue
            name = parts[-1] if tree else names[path]
            into = Path(there[tree]).joinpath(*parts[:-1]) if tree else folder
            step, start = _step(name, number, len(plan)), before
            part = folder / _part_name(f".{name[:60]}", vm, path)

            def copy(
                patience: Patience,
                path: str = path,
                name: str = name,
                into: Path = into,
                part: Path = part,
                step: str = step,
                start: int = start,
                share: float = (number - 1) / len(plan),
            ) -> bool:
                nonlocal before
                try:
                    with part.open("a+b") as stream:
                        held = stream.tell() if guest.runs else 0
                        stream.seek(0)
                        digest = _digest_of(stream, held)
                        if held and not guest.begins_with(path, held, digest.hexdigest()):
                            held, digest = 0, hashlib.sha256()
                        stream.truncate(held)
                        before = start + held
                        for block in files.read(path, held):
                            # The size is not known before the end: only the amount is told.
                            before += len(block)
                            patience.went_on()
                            task.measure("receiving", before)
                            task.report(share, step)
                            if shutil.disk_usage(folder).free < KEEP_FREE + len(block):
                                raise ApiException(
                                    409, "files.disk_full", f"{folder} is almost full"
                                )
                            digest.update(block)
                            stream.write(block)
                    # A log written meanwhile differs without being damaged: told, not refused.
                    same = guest.runs and guest.sha256(path) == digest.hexdigest()
                    target = _free_name(into, name)
                    part.rename(target)
                    there[path] = str(target)
                    return same
                except BaseException as exc:
                    if not (guest.runs and is_lost(exc)):
                        part.unlink(missing_ok=True)
                    raise

            verified &= _insist(task, copy)
            task.leftovers.mark(fetched=there, verified=verified)
        return {"path": there[paths[0]], "files": len(plan), "verified": verified}

    return job
