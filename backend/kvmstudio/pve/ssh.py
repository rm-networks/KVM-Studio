"""The disks of a Proxmox VE server, read and sent over SSH.

The API of the server has no way to download a disk. The server exports the
volume read only on a private socket (qemu-nbd), SSH carries that socket here,
and qemu copies it, skipping what is empty. It takes root, like everything
that reads a disk of the server.

A disk sent through the API starts again when the connection breaks. Over SSH it
is written straight to its storage, and goes on from what is there.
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
import subprocess
import tempfile
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from ..errors import ApiException

SSH_TIMEOUT = 15
RETRY_S = 1.0
BLOCK = 1024 * 1024
# What ssh ends with when the connection fails, and not the script.
_SSH_FAILED = 255
_PASSWORD = "KVMSTUDIO_SSH_PASSWORD"  # noqa: S105 - the name of a variable

# Activates the volume (an LVM volume of a stopped VM may not be), prints its path.
_VOLUME_PATH = (
    "my $c = PVE::Storage::config(); PVE::Storage::activate_volumes($c, [$ARGV[0]]); "
    "print scalar PVE::Storage::path($c, $ARGV[0]);"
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
    """The ed25519 key the server shows now: "ssh-ed25519 AAAA..."."""
    try:
        out = subprocess.run(  # noqa: S603
            [_tool("ssh-keyscan"), "-T", str(SSH_TIMEOUT), "-t", "ed25519", "--", address],
            capture_output=True,
            text=True,
            timeout=SSH_TIMEOUT + 5,
            check=False,
        ).stdout
    except subprocess.TimeoutExpired as exc:
        raise ApiException(503, "pve.ssh_unreachable", f"{address}: no answer") from exc
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[1] == "ssh-ed25519":
            return f"{parts[1]} {parts[2]}"
    raise ApiException(503, "pve.ssh_unreachable", f"{address} does not answer on SSH")


def key_fingerprint(key: str) -> str:
    """As ssh-keygen -l prints it."""
    try:
        blob = base64.b64decode(key.split()[1], validate=True)
    except (IndexError, binascii.Error) as exc:
        raise ApiException(502, "pve.bad_answer", "unreadable SSH key") from exc
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


def _remote_script(folder: str, volume: str, fmt: str) -> str:
    """Exports the volume until our end of the connection closes."""
    d, v, f = shlex.quote(folder), shlex.quote(volume), shlex.quote(fmt)
    return (
        f"umask 077; mkdir {d} || exit 1; "
        f"trap '[ -f {d}/pid ] && kill \"$(cat {d}/pid)\"; rm -rf {d}' EXIT; "
        f"p=$(perl -MPVE::Storage -e {shlex.quote(_VOLUME_PATH)} {v}) || exit 1; "
        f"qemu-nbd --read-only --persistent --fork --pid-file={d}/pid "
        f'--socket={d}/nbd -f {f} "$p" || exit 1; '
        "echo ready; cat > /dev/null"
    )


# Starts ssh with these options, for this script to run on the server.
_Start = Callable[[list[str], str], subprocess.Popen[bytes]]


@contextmanager
def _login(address: str, key: str, password: str) -> Iterator[tuple[Path, _Start]]:
    """A private folder, and what connects to the server as root from it."""
    work = Path(tempfile.mkdtemp(prefix="kvmstudio-"))  # 0700
    try:
        name = "kvmstudio-server"
        (work / "known_hosts").write_text(f"{name} {key}\n", encoding="ascii")
        askpass = work / "askpass"
        askpass.write_text(f"#!/bin/sh\nprintf '%s\\n' \"${_PASSWORD}\"\n", encoding="ascii")
        askpass.chmod(0o700)
        options = {
            "UserKnownHostsFile": work / "known_hosts",
            "GlobalKnownHostsFile": "/dev/null",
            "HostKeyAlias": name,
            "HostKeyAlgorithms": "ssh-ed25519",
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
        base = [_tool("ssh"), "-F", "none", "-T"]
        for option, value in options.items():
            base += ["-o", f"{option}={value}"]
        env = {
            **os.environ,
            "SSH_ASKPASS": str(askpass),
            "SSH_ASKPASS_REQUIRE": "force",
            _PASSWORD: password,
        }

        def start(more: list[str], script: str) -> subprocess.Popen[bytes]:
            return subprocess.Popen(  # noqa: S603
                [*base, *more, "-l", "root", "--", address, script],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
            )

        yield work, start
    finally:
        shutil.rmtree(work, ignore_errors=True)


@contextmanager
def remote_volume(address: str, key: str, password: str, volume: str, fmt: str) -> Iterator[Path]:
    """The local socket (NBD) serving volume, for as long as the block runs.

    When the connection breaks it is made again behind the same socket, where
    the one who reads (qemu) comes back by itself.
    """
    with _login(address, key, password) as (work, start):
        local = work / "nbd"

        def connect() -> subprocess.Popen[bytes]:
            local.unlink(missing_ok=True)
            remote = f"/run/kvmstudio-{secrets.token_hex(8)}"
            made = start(["-L", f"{local}:{remote}/nbd"], _remote_script(remote, volume, fmt))
            _first_line(made, address)
            return made

        proc, over = connect(), threading.Event()

        def keep() -> None:
            nonlocal proc
            while not over.wait(RETRY_S):
                if proc.poll() is not None:
                    _end(proc)
                    with contextlib.suppress(ApiException):
                        proc = connect()

        keeper = threading.Thread(target=keep, name="ssh-volume", daemon=True)
        keeper.start()
        try:
            yield local
        finally:
            over.set()
            keeper.join()
            _end(proc)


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
    with _login(address, key, password) as (_work, start), file.open("rb") as data:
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
            _end(proc)


def file_sum(address: str, key: str, password: str, volume: str) -> str:
    """SHA-1 of a file of the server, read again from its disk."""
    with _login(address, key, password) as (_work, start):
        proc = start([], f'{_file_of(volume)}; sha1sum < "$p"')
        try:
            if proc.stdout is None:  # never: it is a pipe
                raise ApiException(500, "pve.ssh_failed", "no output from ssh")
            found = proc.stdout.read().decode(errors="replace").split()
            _check_end(proc, address)
            return found[0] if found else ""
        finally:
            _end(proc)


def _file_of(volume: str) -> str:
    return f"p=$(perl -MPVE::Storage -e {shlex.quote(_FILE_PATH)} {shlex.quote(volume)}) || exit 1"


def _write_script(volume: str) -> str:
    """Says how much of the file is there, then writes what comes at that place."""
    return (
        f'{_file_of(volume)}; [ -e "$p" ] || : > "$p" || exit 1; s=$(stat -c %s "$p"); echo "$s"; '
        'exec dd of="$p" bs=1M iflag=fullblock oflag=seek_bytes seek="$s" conv=notrunc status=none'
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
    _end(proc)
    if code in (_SSH_FAILED, -9):
        raise _broken(address, error)
    raise ApiException(502, "pve.ssh_failed", error or f"{address}: the connection ended")


def _end(proc: subprocess.Popen[bytes]) -> None:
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
