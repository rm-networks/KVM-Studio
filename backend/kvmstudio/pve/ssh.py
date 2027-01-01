"""The disks of a Proxmox VE server, read and sent over SSH.

The API of the server has no way to download a disk. The server exports the
volume read only on a private socket (qemu-nbd), SSH carries that socket here,
and qemu copies it, skipping what is empty. It takes root, like everything
that reads a disk of the server.

The ssh of Windows only carries network ports. There the disk comes through a port
of this computer that any program can reach, so its two ends prove to each other
that they hold a key made for this copy, and what goes through is encrypted.

A disk sent through the API starts again when the connection breaks. Over SSH it
is written straight to its storage, and goes on from what is there (not on
Windows: see SENDS).
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import hashlib
import os
import secrets
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Protocol

from ..backend.types import ServedDisk
from ..errors import ApiException
from ..services import nbd

SSH_TIMEOUT = 15
RETRY_S = 1.0
# A cut network is not told to the server, which would hold the disk for hours: it stops
# serving it when it hears nothing for a while.
_BEAT_S = 5.0
_SILENCE_S = 30
BLOCK = 1024 * 1024
# What ssh ends with when the connection fails, and not the script.
_SSH_FAILED = 255
# A console program started by a window must not open a console on Windows.
NO_WINDOW: int = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_PASSWORD = "KVMSTUDIO_SSH_PASSWORD"  # noqa: S105 - the name of a variable

# The ssh of Windows takes about 2 MiB a second on its input: too slow for a disk.
SENDS = sys.platform != "win32"
# Who the server lets read a disk it serves with a key.
_KEY_NAME = "kvmstudio"

# Activates the volume (an LVM volume of a stopped VM may not be), prints its path,
# then the one of its snapshot: the same when both are in one file.
_VOLUME_PATH = (
    "my $c = PVE::Storage::config(); my ($v, $s) = @ARGV; "
    "PVE::Storage::activate_volumes($c, [$v], $s || undef); "
    "print scalar PVE::Storage::path($c, $v), qq(\\n), "
    "scalar PVE::Storage::path($c, $v, $s || undef), qq(\\n);"
)
# Prints where a file is, there already or not.
_FILE_PATH = (
    "my $c = PVE::Storage::config(); my ($s) = PVE::Storage::parse_volume_id($ARGV[0]); "
    "PVE::Storage::activate_storage($c, $s); print scalar PVE::Storage::path($c, $ARGV[0]);"
)


def _tool(name: str) -> str:
    exe = shutil.which(name)
    if exe is None:
        raise ApiException(503, "pve.no_ssh", f"{name} is not installed")
    return exe


def host_key(address: str) -> str:
    """The key the server shows now, "ssh-ed25519 AAAA...", or the ECDSA one of an ESXi."""
    if sys.platform == "win32":
        return _key_seen_by_ssh(address)
    try:
        out = subprocess.run(  # noqa: S603
            [_tool("ssh-keyscan"), "-T", str(SSH_TIMEOUT), "-t", "ed25519,ecdsa", "--", address],
            capture_output=True,
            text=True,
            timeout=SSH_TIMEOUT + 5,
            check=False,
        ).stdout
    except subprocess.TimeoutExpired as exc:
        raise ApiException(503, "pve.ssh_unreachable", f"{address}: no answer") from exc
    return _best_key(out.splitlines(), address)


def _best_key(lines: list[str], address: str) -> str:
    found = {parts[1]: parts[2] for parts in map(str.split, lines) if len(parts) == 3}
    for kind in _KEYS:
        if kind in found:
            return f"{kind} {found[kind]}"
    raise ApiException(503, "pve.ssh_unreachable", f"{address} does not answer on SSH")


def _key_seen_by_ssh(address: str) -> str:
    """The same, noted by ssh itself: the ssh-keyscan of Windows fails with recent servers."""
    with tempfile.TemporaryDirectory(prefix="kvmstudio-") as work:
        seen = Path(work) / "known_hosts"
        options = {
            "UserKnownHostsFile": _quoted(seen),
            "GlobalKnownHostsFile": os.devnull,
            "HashKnownHosts": "no",
            "HostKeyAlgorithms": ",".join(_KEYS),
            "StrictHostKeyChecking": "accept-new",
            # Nobody logs in: the key comes before that.
            "PreferredAuthentications": "none",
            "ConnectTimeout": SSH_TIMEOUT,
        }
        command = [*_ssh(options), "-l", "root", "--", address, "exit"]
        with contextlib.suppress(subprocess.TimeoutExpired):
            subprocess.run(  # noqa: S603
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=SSH_TIMEOUT + 5,
                check=False,
                creationflags=NO_WINDOW,
            )
        lines = seen.read_text(encoding="ascii").splitlines() if seen.exists() else []
    return _best_key(lines, address)


def _quoted(path: Path) -> str:
    """A path in an option of ssh, which would cut it at its spaces."""
    return f'"{path.as_posix()}"'


def _ssh(options: dict[str, object]) -> list[str]:
    command = [_tool("ssh"), "-F", "none", "-T"]
    for option, value in options.items():
        command += ["-o", f"{option}={value}"]
    return command


def key_fingerprint(key: str) -> str:
    """As ssh-keygen -l prints it."""
    try:
        blob = base64.b64decode(key.split()[1], validate=True)
    except (IndexError, binascii.Error) as exc:
        raise ApiException(502, "pve.bad_answer", "unreadable SSH key") from exc
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


def _remote_script(
    folder: str,
    volume: str,
    fmt: str,
    *,
    keyed: bool = False,
    snapshot: str = "",
    write: bool = False,
    then: str = f"echo ready; bash -c 'while read -r -t {_SILENCE_S}; do :; done'",
) -> str:
    """Exports the volume until our end of the connection closes.

    keyed: only to who holds the key that is the first line of the input.
    snapshot: the disk as it was then. Read only, the VM may be using it.
    """
    d, v, f = shlex.quote(folder), shlex.quote(volume), shlex.quote(fmt)
    take = f"read -r k; printf '{_KEY_NAME}:%s\\n' \"$k\" > {d}/keys.psk; " if keyed else ""
    mode = "--discard=unmap --detect-zeroes=unmap" if write else "--read-only"
    share = "" if write else ",force-share=on"
    only = f"--object tls-creds-psk,id=key,endpoint=server,dir={d} --tls-creds key "
    return (
        f"umask 077; mkdir {d} || exit 1; "
        f"trap '[ -f {d}/pid ] && kill \"$(cat {d}/pid)\"; rm -rf {d}' EXIT; "
        f"{take}"
        f"p=$(perl -MPVE::Storage -e {shlex.quote(_VOLUME_PATH)} {v} {shlex.quote(snapshot)}) "
        "|| exit 1; b=${p%%\n*}; p=${p#*\n}; l=; "
        + (
            f'[ "$b" = "$p" ] && l={shlex.quote(f"--load-snapshot=snapshot.name={snapshot}")}; '
            if snapshot
            else ""
        )
        + f"qemu-nbd {only if keyed else ''}{mode} --persistent --fork --pid-file={d}/pid "
        f'--socket={d}/nbd ${{l:+"$l"}} --image-opts '
        f'"driver={f},file.filename=$p{share}" || exit 1; {then}'
    )


def _ask_pass(folder: Path) -> Path:
    """The program ssh asks for the password, which it finds in its environment."""
    if sys.platform == "win32":
        program = folder / "askpass.cmd"
        # !name! and not %name%: cmd would run what a password holds, such as &.
        lines = [
            "@echo off",
            "chcp 65001 > nul",
            "setlocal EnableDelayedExpansion",
            f"echo(!{_PASSWORD}!",
        ]
        program.write_bytes("".join(f"{line}\r\n" for line in lines).encode("ascii"))
        return program
    program = folder / "askpass"
    program.write_text(f"#!/bin/sh\nprintf '%s\\n' \"${_PASSWORD}\"\n", encoding="ascii")
    program.chmod(0o700)
    return program


# The keys looked at, the best first.
_KEYS = ("ssh-ed25519", "ecdsa-sha2-nistp256")


# Starts ssh with these options, for this script to run on the server.
class Start(Protocol):
    def __call__(
        self, more: list[str], script: str, terminal: int | None = None
    ) -> subprocess.Popen[bytes]:
        """terminal: the end of one it runs in, instead of pipes."""


@contextmanager
def login(
    address: str, key: str, password: str, user: str = "root"
) -> Iterator[tuple[Path, Start]]:
    """A private folder, and what connects to the server from it."""
    work = Path(tempfile.mkdtemp(prefix="kvmstudio-"))  # 0700
    try:
        name = "kvmstudio-server"
        (work / "known_hosts").write_text(f"{name} {key}\n", encoding="ascii")
        askpass = _ask_pass(work)
        options: dict[str, object] = {
            "UserKnownHostsFile": _quoted(work / "known_hosts"),
            "GlobalKnownHostsFile": os.devnull,
            "HostKeyAlias": name,
            "HostKeyAlgorithms": key.split()[0],
            "StrictHostKeyChecking": "yes",
            "PreferredAuthentications": "publickey,password,keyboard-interactive",
            "NumberOfPasswordPrompts": 1,
            "ConnectTimeout": SSH_TIMEOUT,
            # A network that is cut is noticed in fifteen seconds.
            "ServerAliveInterval": 5,
            "ServerAliveCountMax": 3,
            "ExitOnForwardFailure": "yes",
            "ForwardAgent": "no",
            "ControlPath": "none",
        }
        base = _ssh(options)
        env = {
            **os.environ,
            "SSH_ASKPASS": str(askpass),
            "SSH_ASKPASS_REQUIRE": "force",
            _PASSWORD: password,
        }

        def start(
            more: list[str], script: str, terminal: int | None = None
        ) -> subprocess.Popen[bytes]:
            pipe = subprocess.PIPE if terminal is None else terminal
            return subprocess.Popen(  # noqa: S603
                [*base, *more, "-l", user, "--", address, *([script] if script else [])],
                stdin=pipe,
                stdout=pipe,
                stderr=pipe,
                start_new_session=terminal is not None,
                env=env,
                creationflags=NO_WINDOW,
            )

        yield work, start
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _served(work: Path) -> tuple[ServedDisk, str]:
    """Where the disk will be read on this computer, and its key when it has one."""
    if sys.platform != "win32":
        return ServedDisk(socket=work / "nbd"), ""
    key = secrets.token_hex(32)
    keys = work / "keys"
    keys.mkdir()
    (keys / "keys.psk").write_bytes(f"{_KEY_NAME}:{key}\n".encode("ascii"))
    return ServedDisk(port=_free_port(), keys=keys, key_name=_KEY_NAME), key


@contextmanager
def remote_volume(
    address: str,
    key: str,
    password: str,
    volume: str,
    fmt: str,
    *,
    snapshot: str = "",
    write: bool = False,
) -> Iterator[ServedDisk]:
    """volume, served on this computer (NBD) for as long as the block runs.

    snapshot: as it was then.

    When the connection breaks it is made again behind the same place, where
    the one who reads (qemu) comes back by itself.
    """
    with login(address, key, password) as (work, start):
        served, secret = _served(work)

        def connect() -> subprocess.Popen[bytes]:
            if served.socket is not None:
                served.socket.unlink(missing_ok=True)
            here = served.socket or f"127.0.0.1:{served.port}"
            remote = f"/run/kvmstudio-{secrets.token_hex(8)}"
            script = _remote_script(
                remote, volume, fmt, keyed=bool(secret), snapshot=snapshot, write=write
            )
            made = start(["-L", f"{here}:{remote}/nbd"], script)
            if secret and made.stdin is not None:
                with contextlib.suppress(OSError):  # what ssh says of it comes next
                    made.stdin.write(f"{secret}\n".encode("ascii"))
                    made.stdin.flush()
            _first_line(made, address)
            return made

        proc, over = connect(), threading.Event()

        def keep() -> None:
            nonlocal proc
            beat = time.monotonic()
            while not over.wait(RETRY_S):
                if proc.stdin is not None and time.monotonic() - beat > _BEAT_S:
                    beat = time.monotonic()
                    with contextlib.suppress(OSError):  # ssh has ended: seen below
                        proc.stdin.write(b"\n")
                        proc.stdin.flush()
                if proc.poll() is not None:
                    end(proc)
                    with contextlib.suppress(ApiException):
                        proc = connect()

        keeper = threading.Thread(target=keep, name="ssh-volume", daemon=True)
        keeper.start()
        try:
            yield served
        finally:
            over.set()
            keeper.join()
            end(proc)


def disk_digests(
    address: str, key: str, password: str, volume: str, fmt: str, snapshot: str = ""
) -> Iterator[tuple[int, str]]:
    """The digest of each block of a disk, worked out by the server (services.nbd)."""
    folder = f"/run/kvmstudio-{secrets.token_hex(8)}"
    program = shlex.quote(Path(nbd.__file__).read_text(encoding="utf-8"))
    script = _remote_script(
        folder, volume, fmt, snapshot=snapshot,
        then=f"nice -n 10 python3 -c {program} {folder}/nbd",
    )  # fmt: skip
    with login(address, key, password) as (_work, start):
        proc = start([], script)
        try:
            for line in proc.stdout or ():
                number, _, found = line.decode("ascii", "replace").strip().partition(" ")
                if number == "end":
                    return
                if number.isdigit():
                    yield int(number), found
            _check_end(proc, address)
            raise ApiException(502, "pve.ssh_failed", f"{volume}: its content was not read")
        finally:
            end(proc)


def send_file(
    address: str,
    key: str,
    password: str,
    volume: str,
    file: Path,
    on_sent: Callable[[int], None],
) -> None:
    """Write file as this volume of a storage made of files, from where it stands there.

    on_sent hears how far the file is. "pve.unreachable" when the connection
    breaks: called again, it goes on.
    """
    size = file.stat().st_size
    with login(address, key, password) as (_work, start), file.open("rb") as data:
        proc = start([], _write_script(volume))
        try:
            said = _first_line(proc, address)
            held = int(said) if said.isdigit() else -1
            if not 0 <= held <= size or proc.stdin is None:
                raise ApiException(502, "pve.ssh_failed", f"{volume}: {said!r}")
            on_sent(held)
            data.seek(held)
            try:
                while block := data.read(BLOCK):
                    proc.stdin.write(block)
                    held += len(block)
                    on_sent(held)
                proc.stdin.close()
            except OSError:
                pass  # what ssh says of it comes next
            _check_end(proc, address)
        finally:
            end(proc)


def file_sum(address: str, key: str, password: str, volume: str) -> str:
    """SHA-1 of a file of the server, read again from its disk."""
    with login(address, key, password) as (_work, start):
        proc = start([], f'{_file_of(volume)}; exec nice -n 19 ionice -c 3 sha1sum < "$p"')
        try:
            if proc.stdout is None:  # never: it is a pipe
                raise ApiException(500, "pve.ssh_failed", "no output from ssh")
            found = proc.stdout.read().decode(errors="replace").split()
            _check_end(proc, address)
            return found[0] if found else ""
        finally:
            end(proc)


def _file_of(volume: str) -> str:
    return f"p=$(perl -MPVE::Storage -e {shlex.quote(_FILE_PATH)} {shlex.quote(volume)}) || exit 1"


def _write_script(volume: str) -> str:
    """Says how much of the file is there, then writes what comes at that place."""
    return (
        f'{_file_of(volume)}; [ -e "$p" ] || : > "$p" || exit 1; '
        # The one a cut network left waiting: it would hold the room of the file once removed.
        'for o in /proc/[0-9]*/fd/1; do [ "$o" -ef "$p" ] && o=${o#/proc/} && kill "${o%%/*}"; '
        "done; "
        # From a whole block: writes past the memory take nothing else.
        's=$(($(stat -c %s "$p") / 1048576 * 1048576)); echo "$s"; '
        # Past the memory of the server where the storage can: a large file would fill it
        # with writes to come, and a slow disk would then hold everything else up.
        'f=seek_bytes; dd if=/dev/null of="$p" oflag=direct conv=notrunc status=none 2>/dev/null '
        "&& f=seek_bytes,direct; "
        'exec dd of="$p" bs=1M iflag=fullblock oflag="$f" seek="$s" conv=notrunc status=none'
    )


def _check_end(proc: subprocess.Popen[bytes], address: str) -> None:
    error = proc.stderr.read().decode(errors="replace").strip() if proc.stderr else ""
    if proc.wait() == 0:
        return
    if proc.returncode == _SSH_FAILED:
        raise _broken(address, error)
    raise ApiException(502, "pve.ssh_failed", error or f"{address}: ended with {proc.returncode}")


def _broken(address: str, error: str) -> ApiException:
    if "Permission denied" in error:
        return ApiException(403, "pve.ssh_denied", f"{address}: {error}")
    if "Host key verification failed" in error:
        return ApiException(409, "pve.ssh_failed", f"{address}: {error}")
    return ApiException(503, "pve.unreachable", f"{address}: {error or 'the connection ended'}")


def _first_line(proc: subprocess.Popen[bytes], address: str) -> str:
    """What the script says once it is ready; ends ssh when that never comes."""
    if proc.stdout is None or proc.stderr is None:  # never: both are pipes
        raise ApiException(500, "pve.ssh_failed", "no output from ssh")
    # Read first, or a silent server would hold us for ever.
    timer = threading.Timer(4 * SSH_TIMEOUT, proc.kill)
    timer.start()
    try:
        line = proc.stdout.readline()
    finally:
        timer.cancel()
    if line.endswith(b"\n"):
        return line.decode(errors="replace").strip()
    try:
        # On its own the script ends with 1; ssh gives another number when it is what fails.
        code = proc.wait(timeout=SSH_TIMEOUT)
    except subprocess.TimeoutExpired:
        proc.kill()
        code = proc.wait()
    error = proc.stderr.read().decode(errors="replace").strip()
    end(proc)
    if code in (_SSH_FAILED, -9):
        raise _broken(address, error)
    raise ApiException(502, "pve.ssh_failed", error or f"{address}: the connection ended")


def end(proc: subprocess.Popen[bytes]) -> None:
    # The end of its input tells the server to stop exporting and clean up.
    with contextlib.suppress(OSError):
        if proc.stdin is not None:
            proc.stdin.close()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    for pipe in (proc.stdout, proc.stderr):
        if pipe is not None:
            pipe.close()
