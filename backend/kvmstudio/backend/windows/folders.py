"""Folders of the computer shared with a VM.

QEMU has no virtiofs on Windows. The folders go through a channel of the VM, as
SPICE does it: spice-webdavd, in the guest, listens on its port 9843 and sends
every connection here, cut into frames (client, size, data), where they are
served by common/webdav.py. No network is needed, and no other VM sees them.
"""

from __future__ import annotations

import contextlib
import io
import logging
import queue
import socket
import struct
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO, cast

from ...config import Config
from ..common import webdav
from ..common.folder_rules import check_folder, check_name
from ..errors import Conflict, NotFound
from ..types import SharedFolder
from . import local_socket
from .store import Machine, Store

if TYPE_CHECKING:
    from .runtime import Runtime

log = logging.getLogger(__name__)

HEAD = struct.Struct("<qH")
MOST = 0xFFFF
MAX_CLIENTS = 64
WAITING = 32
RETRY_S = 0.5


class _Input(io.RawIOBase):
    """What the guest sent on one connection."""

    def __init__(self) -> None:
        self._blocks: queue.Queue[bytes] = queue.Queue(WAITING)
        self._rest = b""
        self.over = threading.Event()

    def readable(self) -> bool:
        return True

    def put(self, data: bytes) -> None:
        """Waits while the disk is slower than the guest; b"" for the end."""
        while not self.over.is_set():
            with contextlib.suppress(queue.Full):
                return self._blocks.put(data, timeout=0.5)

    def end(self) -> None:
        self.over.set()

    def readinto(self, buffer: memoryview) -> int:  # type: ignore[override]
        while not self._rest:
            try:
                self._rest = self._blocks.get(timeout=0.5)
            except queue.Empty:
                if self.over.is_set():
                    return 0
                continue
            if not self._rest:
                self.over.set()
                return 0
        size = min(len(buffer), len(self._rest))
        buffer[:size] = self._rest[:size]
        self._rest = self._rest[size:]
        return size


class _Output(io.RawIOBase):
    def __init__(self, send: Callable[[bytes], None]) -> None:
        self._send = send

    def writable(self) -> bool:
        return True

    def write(self, data: bytes) -> int:  # type: ignore[override]
        self._send(bytes(data))
        return len(data)


class Channel:
    """The connections of a guest, over the one channel of its VM."""

    def __init__(self, sock: socket.socket, shares: webdav.Shares) -> None:
        self._sock = sock
        self._shares = shares
        self._clients: dict[int, _Input] = {}
        self._sending = threading.Lock()

    def run(self) -> None:
        """Until the channel closes."""
        try:
            with self._sock.makefile("rb") as frames:
                while len(head := frames.read(HEAD.size)) == HEAD.size:
                    client, size = HEAD.unpack(head)
                    data = frames.read(size)
                    if len(data) < size:
                        break
                    self._receive(client, data)
        except OSError:
            pass
        finally:
            for source in list(self._clients.values()):
                source.end()

    def _receive(self, client: int, data: bytes) -> None:
        source = self._clients.get(client)
        if source is not None:
            source.put(data)
        elif data:
            if len(self._clients) >= MAX_CLIENTS:
                return self._send(client, b"")
            source = self._clients[client] = _Input()
            source.put(data)
            threading.Thread(target=self._serve, args=(client, source), daemon=True).start()

    def _serve(self, client: int, source: _Input) -> None:
        def send(data: bytes) -> None:
            if source.over.is_set():
                raise ConnectionError("the guest closed the connection")
            for at in range(0, len(data), MOST):
                self._send(client, data[at : at + MOST])

        reader = io.BufferedReader(source, webdav.BLOCK)
        try:
            webdav.Handler(self._shares, reader, cast(BinaryIO, _Output(send)))
        except (OSError, ValueError):
            pass  # cut
        except Exception:
            log.exception("a request to the shared folders failed")
        finally:
            source.end()
            self._clients.pop(client, None)
            with contextlib.suppress(OSError):
                self._send(client, b"")

    def _send(self, client: int, data: bytes) -> None:
        with self._sending:
            self._sock.sendall(HEAD.pack(client, len(data)) + data)


class Server:
    """Serves the folders of every running VM that has some."""

    def __init__(self) -> None:
        self._open: dict[str, socket.socket] = {}
        # What stands for each start of a VM: only its own thread goes on.
        self._wanted: dict[str, object] = {}
        self._lock = threading.Lock()

    def start(self, machine: Machine, path: Path) -> None:
        with self._lock:
            if not machine.folders or machine.uuid in self._wanted:
                return
            start = self._wanted[machine.uuid] = object()
        shares = webdav.Shares(list(machine.folders))
        threading.Thread(
            target=self._keep, args=(machine.uuid, start, path, shares), daemon=True
        ).start()

    def _keep(self, uuid: str, start: object, path: Path, shares: webdav.Shares) -> None:
        # A VM that goes back to a snapshot starts again at once, with a thread of its own.
        while self._wanted.get(uuid) is start:
            try:
                sock = local_socket.connect(path)
            except OSError:
                time.sleep(RETRY_S)
                continue
            with self._lock:
                if self._wanted.get(uuid) is not start:
                    sock.close()
                    return
                self._open[uuid] = sock
            Channel(sock, shares).run()
            with self._lock:
                if self._open.get(uuid) is sock:
                    del self._open[uuid]
            sock.close()

    def again(self, uuid: str) -> None:
        """The guest left the channel, maybe in the middle of a frame: start a new one."""
        with self._lock:
            sock = self._open.get(uuid)
            if sock is not None:
                with contextlib.suppress(OSError):
                    sock.shutdown(socket.SHUT_RDWR)

    def stop(self, uuid: str) -> None:
        with self._lock:
            self._wanted.pop(uuid, None)
        self.again(uuid)


class Folders:
    def __init__(self, store: Store, runtime: Runtime) -> None:
        self._store = store
        self._runtime = runtime

    def all(self, uuid: str) -> list[SharedFolder]:
        return list(self._store.get(uuid).folders)

    def _check_off(self, uuid: str) -> None:
        self._runtime.not_suspended(uuid)
        if self._runtime.active(uuid):
            raise Conflict("vm.not_shut_off", "Power the virtual machine off first")

    def add(
        self, config: Config, uuid: str, name: str, path: str, *, read_only: bool
    ) -> SharedFolder:
        check_name(name)
        folder, only_read = check_folder(config, path)
        self._check_off(uuid)
        with self._store.edit(uuid) as machine:
            if any(f.name.casefold() == name.casefold() for f in machine.folders):
                raise Conflict("folder.exists", f"{name} is already shared")
            added = SharedFolder(name, str(folder), read_only or only_read)
            machine.folders.append(added)
        return added

    def remove(self, uuid: str, name: str) -> None:
        self._check_off(uuid)
        with self._store.edit(uuid) as machine:
            left = [f for f in machine.folders if f.name != name]
            if len(left) == len(machine.folders):
                raise NotFound("folder.not_shared", f"{name} is not shared")
            machine.folders = left
