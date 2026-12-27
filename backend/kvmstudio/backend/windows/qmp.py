"""The control channel of a QEMU process (QMP: one JSON object per line).

One thread reads the channel: it hands each reply to the caller waiting for
it and each event to the listener. Callers may come from any thread.
"""

from __future__ import annotations

import contextlib
import itertools
import json
import socket
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from . import local_socket

TIMEOUT = 30.0
# QEMU greets a new client at once, unless it already serves another one.
GREETING_TIMEOUT = 5.0

Event = Callable[[str, dict[str, Any]], None]


class QmpError(Exception):
    """QEMU refused a command."""

    def __init__(self, kind: str, detail: str) -> None:
        super().__init__(detail)
        self.kind = kind


class QmpClosed(Exception):
    """The process is gone, or no longer answers."""


class QmpLate(QmpClosed):
    """The process runs, but takes too long to answer."""


class QmpBusy(Exception):
    """The process runs, but another client holds its control channel."""


class _Waiting:
    def __init__(self) -> None:
        self.done = threading.Event()
        self.reply: dict[str, Any] | None = None


class Qmp:
    def __init__(
        self, path: Path, on_event: Event | None = None, on_close: Callable[[], None] | None = None
    ) -> None:
        """Connect to the process listening at path.

        QmpClosed when there is none, QmpBusy when it serves another client: the
        two must never be confused, a VM taken for stopped would be started twice.
        """
        self._on_event = on_event
        self._on_close = on_close
        self._ids = itertools.count(1)
        self._waiting: dict[int, _Waiting] = {}
        self._lock = threading.Lock()
        self._closed = False
        # Known by whoever started the process; 0 otherwise.
        self.pid = 0
        self._holder: int | None = None
        try:
            self._sock = local_socket.connect(path, timeout=GREETING_TIMEOUT)
        except OSError as exc:
            raise QmpClosed(str(exc)) from exc
        self._file = self._sock.makefile("rb")
        try:
            greeting = json.loads(self._file.readline() or b"null")
        except TimeoutError as exc:
            self._release()
            raise QmpBusy(f"another program controls {path}") from exc
        except (OSError, ValueError) as exc:
            self._release()
            raise QmpClosed(str(exc)) from exc
        if not isinstance(greeting, dict) or "QMP" not in greeting:
            self._release()
            raise QmpClosed("no QMP greeting")
        version = greeting["QMP"]["version"]["qemu"]
        self.version = (int(version["major"]), int(version["minor"]), int(version["micro"]))
        # The reader waits for events as long as the process lives.
        self._sock.settimeout(None)
        self._reader = threading.Thread(target=self._read, name="qmp", daemon=True)
        self._reader.start()
        self.execute("qmp_capabilities")

    @property
    def closed(self) -> bool:
        return self._closed

    @contextlib.contextmanager
    def held(self) -> Iterator[None]:
        """QEMU answers nothing while it saves or loads the memory of a VM, for minutes
        when there is a lot of it: this thread waits, the others are told at once."""
        before, self._holder = self._holder, threading.get_ident()
        try:
            yield
        finally:
            self._holder = before

    def execute(self, command: str, /, **arguments: Any) -> Any:
        """Run a command and return its result."""
        holder = self._holder
        if holder not in (None, threading.get_ident()):
            raise QmpError("GenericError", "a snapshot is being saved or loaded")
        number = next(self._ids)
        message: dict[str, Any] = {"execute": command, "id": number}
        if arguments:
            message["arguments"] = arguments
        waiting = _Waiting()
        with self._lock:
            if self._closed:
                raise QmpClosed("the process has ended")
            self._waiting[number] = waiting
            try:
                self._sock.sendall(json.dumps(message).encode() + b"\n")
            except OSError as exc:
                del self._waiting[number]
                raise QmpClosed(str(exc)) from exc
        if not waiting.done.wait(TIMEOUT if holder is None else None):
            with self._lock:
                self._waiting.pop(number, None)
            raise QmpLate(f"no answer to {command} after {TIMEOUT:.0f} s")
        reply = waiting.reply
        if reply is None:
            raise QmpClosed("the process has ended")
        if "error" in reply:
            error = reply["error"]
            raise QmpError(str(error.get("class")), str(error.get("desc")))
        return reply.get("return")

    def close(self) -> None:
        """Leave the process running and forget it."""
        self._on_close = None
        with contextlib.suppress(OSError):
            self._sock.shutdown(socket.SHUT_RDWR)
        if threading.current_thread() is not self._reader:
            self._reader.join(timeout=5)

    def _release(self) -> None:
        with contextlib.suppress(OSError):
            self._file.close()
        with contextlib.suppress(OSError):
            self._sock.close()

    def _read(self) -> None:
        try:
            for line in self._file:
                message = json.loads(line)
                if "event" in message:
                    if self._on_event is not None:
                        self._on_event(message["event"], message.get("data") or {})
                    continue
                with self._lock:
                    waiting = self._waiting.pop(message.get("id"), None)
                if waiting is not None:
                    waiting.reply = message
                    waiting.done.set()
        except (OSError, ValueError):
            pass  # the process ended in the middle of a line
        with self._lock:
            self._closed = True
            left = list(self._waiting.values())
            self._waiting.clear()
        for waiting in left:
            waiting.done.set()
        self._release()
        if self._on_close is not None:
            self._on_close()
