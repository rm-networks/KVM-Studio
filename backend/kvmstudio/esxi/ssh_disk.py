"""Writes parts of a disk of an ESXi server, over SSH.

Its API only takes whole files. SSH is turned on for the time of the copy when it
was off, and its key read through the connection we already trust.
"""

from __future__ import annotations

import contextlib
import shlex
import struct
import subprocess
import threading
import time
from collections.abc import Iterator

from ..errors import ApiException
from ..pve import ssh
from ..services import nbd
from ..services.unfinished import Leftovers, Sent
from .client import HOST, EsxiClient, Ref, el, text

_SERVICE = "TSM-SSH"
_WAIT_S = 30.0
_lock = threading.Lock()
# Copies that use SSH now, by server: the last one turns it off.
_users: dict[str, int] = {}

# Run there: says the size of the file, then writes what it is sent. An empty part
# asks for all to be on the disk. Nothing for two minutes: the network may be cut, and the
# file would stay held. Who still writes connects again.
_PROGRAM = """
import os, signal, struct, sys
i, o = sys.stdin.buffer, sys.stdout.buffer
f = os.open(sys.argv[1], os.O_RDWR)
o.write(struct.pack(">Q", os.lseek(f, 0, 2))); o.flush()
while True:
    signal.alarm(120)
    head = i.read(12)
    if len(head) < 12: break
    at, n = struct.unpack(">QI", head)
    if n:
        data = i.read(n)
        if len(data) < n: break
        while data:
            done = os.pwrite(f, data, at)
            at, data = at + done, data[done:]
    else:
        os.fsync(f)
    o.write(b"+"); o.flush()
"""


def _service(client: EsxiClient) -> tuple[Ref, bool]:
    path = "configManager.serviceSystem"
    system = ("HostServiceSystem", text(client.value(HOST, path), "."))
    for row in client.value(system, "serviceInfo.service"):
        if text(row, "key") == _SERVICE:
            return system, text(row, "running") == "true"
    raise ApiException(409, "esxi.no_ssh", "no SSH service on this server")


@contextlib.contextmanager
def turned_on(client: EsxiClient, left: Leftovers | None = None) -> Iterator[None]:
    """SSH answers; off again afterwards if it was.

    left: notes that it is to be turned off, in case the server is lost meanwhile.
    """
    ours_to_stop = Sent(client.host, client.port, "", f"service:{_SERVICE}")
    with _lock:
        system, running = _service(client)
        ours = _users.get(client.host, 0)
        if ours or not running:
            _users[client.host] = ours + 1
        if left is not None and (ours or not running):
            left.add_sent(ours_to_stop)
        if not running:
            client.call("StartService", system, el("id", _SERVICE))
    try:
        yield
    finally:
        with _lock:
            count = _users.get(client.host, 0) - 1
            stopped = count != 0
            if count == 0:
                with contextlib.suppress(ApiException):
                    client.call("StopService", system, el("id", _SERVICE))
                    stopped = True
            if count <= 0:
                _users.pop(client.host, None)
            else:
                _users[client.host] = count
        if left is not None and stopped:
            left.removed(ours_to_stop.volume)


def _on_again(client: EsxiClient) -> None:
    """A server that restarted has SSH off again, in the middle of a copy that turned it on."""
    with _lock, contextlib.suppress(ApiException):
        system, running = _service(client)
        if not running and _users.get(client.host):
            client.call("StartService", system, el("id", _SERVICE))


def turn_off(client: EsxiClient) -> None:
    """What a copy that was cut had turned on, unless another uses it now."""
    with _lock:
        system, running = _service(client)
        if running and not _users.get(client.host):
            client.call("StopService", system, el("id", _SERVICE))


def host_key(client: EsxiClient) -> str:
    """The SSH key of the server, that it gives over HTTPS."""
    key = b"".join(client.fetch("/host/ssh_host_ecdsa_key_pub")).decode("ascii", "replace").split()
    if len(key) < 2 or key[0] != "ecdsa-sha2-nistp256":
        raise ApiException(409, "esxi.no_ssh", "no ECDSA key on this server")
    return " ".join(key[:2])


class Written:
    """A file of a datastore, with the calls of a disk served (services.nbd.Disk)."""

    def __init__(self, proc: subprocess.Popen[bytes], address: str) -> None:
        self._proc, self._address = proc, address
        self.size = int(struct.unpack(">Q", self._take(8))[0])

    def _take(self, count: int) -> bytes:
        data = self._proc.stdout.read(count) if self._proc.stdout else b""
        if len(data) == count:
            return data
        said = self._proc.stderr.read().decode(errors="replace") if self._proc.stderr else ""
        if self._proc.poll() in (None, 255):  # ssh itself: the network
            raise nbd.Lost(said.strip() or f"{self._address}: the connection ended")
        raise OSError(said.strip().rpartition("\n")[2] or "the disk could not be written")

    def _send(self, at: int, data: bytes) -> None:
        if self._proc.stdin is None:
            raise nbd.Lost("closed")
        self._proc.stdin.write(struct.pack(">QI", at, len(data)) + data)
        self._proc.stdin.flush()
        self._take(1)

    def write(self, at: int, data: bytes) -> None:
        self._send(at, data)

    def clear(self, at: int, count: int) -> None:
        self._send(at, bytes(count))

    def flush(self) -> None:
        self._send(0, b"")

    def close(self) -> None:
        ssh.end(self._proc)


def opened(client: EsxiClient, start: ssh.Start, path: str) -> Written:
    """path: "[datastore] folder/name-flat.vmdk"."""
    datastore, _, file = path.removeprefix("[").partition("] ")
    where = shlex.quote(f"/vmfs/volumes/{datastore}/{file}")
    end = time.monotonic() + _WAIT_S
    while True:
        proc = start([], f"exec python3 -c {shlex.quote(_PROGRAM)} {where}")
        try:
            return Written(proc, client.host)
        except nbd.Lost:
            ssh.end(proc)
            if time.monotonic() > end:
                raise
            _on_again(client)
            time.sleep(1)  # the service has just been turned on
        except BaseException:
            ssh.end(proc)
            raise
