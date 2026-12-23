"""The display and the serial console of a running VM, on their local sockets."""

from __future__ import annotations

import contextlib
import socket
import threading
from collections.abc import Callable

from ..errors import Conflict, TimedOut
from ..protocol import SerialChannel
from ..types import DisplayState
from . import local_socket
from .runtime import Live, Runtime
from .store import Store

CHUNK = 65536


class SocketSerial:
    def __init__(self, sock: socket.socket) -> None:
        self._sock = sock
        self._closed = False

    def start(self, on_data: Callable[[bytes], None], on_end: Callable[[], None]) -> None:
        def read() -> None:
            with contextlib.suppress(OSError):
                while data := self._sock.recv(CHUNK):
                    on_data(data)
            on_end()

        threading.Thread(target=read, name="serial", daemon=True).start()

    def send(self, data: bytes) -> None:
        try:
            self._sock.sendall(data)
        except OSError as exc:
            raise TimedOut("serial.stalled", "The serial console does not read") from exc

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        with contextlib.suppress(OSError):
            self._sock.shutdown(socket.SHUT_RDWR)
        self._sock.close()


class Console:
    def __init__(self, store: Store, runtime: Runtime) -> None:
        self._store = store
        self._runtime = runtime

    def _live(self, uuid: str) -> Live:
        self._store.get(uuid)
        live = self._runtime.live(uuid)
        if live is None:
            raise Conflict("libvirt.invalid_state", "The virtual machine is not running")
        return live

    def open_vnc(self, uuid: str) -> socket.socket:
        self._live(uuid)
        try:
            return local_socket.connect(self._runtime.sockets(uuid).display)
        except OSError as exc:
            raise Conflict("console.no_vnc", str(exc)) from exc

    def open_serial(self, uuid: str) -> SerialChannel:
        if not self._live(uuid).machine.serial:
            raise Conflict("serial.none", "The virtual machine has no serial console")
        try:
            sock = local_socket.connect(self._runtime.sockets(uuid).serial)
        except OSError as exc:
            raise Conflict("serial.busy", str(exc)) from exc
        return SocketSerial(sock)


class Display:
    def __init__(self, store: Store, runtime: Runtime) -> None:
        self._store = store
        self._runtime = runtime

    def info(self, uuid: str) -> DisplayState:
        machine = self._store.get(uuid)
        live = self._runtime.live(uuid)
        shown = live.machine if live is not None else machine
        return DisplayState(
            live=["vnc"] if live is not None else [],
            config=["vnc"],
            clipboard=shown.clipboard,
            clipboard_config=machine.clipboard,
            clipboard_isolated=not machine.clipboard,
            active=live is not None,
            serial=shown.serial,
        )

    def enable_console(self, uuid: str) -> bool:
        """Every VM has a display here: only copy and paste may be missing."""
        with self._store.edit(uuid) as machine:
            machine.clipboard = True
        live = self._runtime.live(uuid)
        return live is not None and not live.machine.clipboard
