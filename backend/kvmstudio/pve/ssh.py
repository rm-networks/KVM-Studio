"""Reading the disks of a Proxmox VE VM over SSH.

The API of the server has no way to download a disk. The server exports the
volume read only on a private socket (qemu-nbd), SSH carries that socket here,
and qemu copies it, skipping what is empty. It takes root, like everything
that reads a disk of the server.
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
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from ..errors import ApiException

SSH_TIMEOUT = 15
READY = b"ready\n"
_PASSWORD = "KVMSTUDIO_SSH_PASSWORD"  # noqa: S105 - the name of a variable

# Activates the volume (an LVM volume of a stopped VM may not be), prints its path.
_VOLUME_PATH = (
    "my $c = PVE::Storage::config(); PVE::Storage::activate_volumes($c, [$ARGV[0]]); "
    "print scalar PVE::Storage::path($c, $ARGV[0]);"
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


@contextmanager
def remote_volume(address: str, key: str, password: str, volume: str, fmt: str) -> Iterator[Path]:
    """The local socket (NBD) serving volume, for as long as the block runs."""
    work = Path(tempfile.mkdtemp(prefix="kvmstudio-"))  # 0700
    try:
        name = "kvmstudio-server"
        (work / "known_hosts").write_text(f"{name} {key}\n", encoding="ascii")
        askpass = work / "askpass"
        askpass.write_text(f"#!/bin/sh\nprintf '%s\\n' \"${_PASSWORD}\"\n", encoding="ascii")
        askpass.chmod(0o700)
        local = work / "nbd"
        remote = f"/run/kvmstudio-{secrets.token_hex(8)}"
        options = {
            "UserKnownHostsFile": work / "known_hosts",
            "GlobalKnownHostsFile": "/dev/null",
            "HostKeyAlias": name,
            "HostKeyAlgorithms": "ssh-ed25519",
            "StrictHostKeyChecking": "yes",
            "PreferredAuthentications": "publickey,password,keyboard-interactive",
            "NumberOfPasswordPrompts": 1,
            "ConnectTimeout": SSH_TIMEOUT,
            "ServerAliveInterval": 15,
            "ExitOnForwardFailure": "yes",
            "ForwardAgent": "no",
            "ControlPath": "none",
        }
        args = [_tool("ssh"), "-F", "none", "-T", "-L", f"{local}:{remote}/nbd"]
        for option, value in options.items():
            args += ["-o", f"{option}={value}"]
        args += ["-l", "root", "--", address, _remote_script(remote, volume, fmt)]
        env = {
            **os.environ,
            "SSH_ASKPASS": str(askpass),
            "SSH_ASKPASS_REQUIRE": "force",
            _PASSWORD: password,
        }
        proc = subprocess.Popen(  # noqa: S603
            args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env
        )
        try:
            _wait_ready(proc, address)
            yield local
        finally:
            _end(proc)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _wait_ready(proc: subprocess.Popen[bytes], address: str) -> None:
    if proc.stdout is None or proc.stderr is None:  # never: both are pipes
        raise ApiException(500, "pve.ssh_failed", "no output from ssh")
    # Read first, or a silent server would hold us for ever.
    timer = threading.Timer(4 * SSH_TIMEOUT, proc.kill)
    timer.start()
    try:
        line = proc.stdout.readline()
    finally:
        timer.cancel()
    if line == READY:
        return
    proc.kill()
    error = proc.stderr.read().decode(errors="replace").strip()
    if "Permission denied" in error:
        raise ApiException(403, "pve.ssh_denied", f"{address}: {error}")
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
