"""The clipboard agent of the Linux guest tools, in front of a made up daemon."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import socket
import struct
import sys
from collections.abc import Iterator
from types import ModuleType
from typing import Any

import pytest

from kvmstudio.backend.common.tools_cd import FILES

if sys.platform == "win32":
    pytest.skip("it runs in Linux guests", allow_module_level=True)

TEXT = struct.pack("=I", 1)


@pytest.fixture(scope="module")
def program() -> ModuleType:
    path = str(FILES / "linux" / "kvm-studio-clipboard")
    loader = importlib.machinery.SourceFileLoader("ks_clipboard", path)
    spec = importlib.util.spec_from_loader("ks_clipboard", loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    dont, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = dont
    return module


class Guest:
    """The agent, its clipboard, and the daemon's side of the connection."""

    def __init__(self, program: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
        self.header = program.HEADER
        self.clipboard: bytes | None = None
        self.daemon, side = socket.socketpair()
        self.daemon.settimeout(1)
        self.agent: Any = program.Agent(side)
        monkeypatch.setattr(program, "copied", lambda: self.clipboard)
        monkeypatch.setattr(program, "screen", lambda: (1280, 768))
        monkeypatch.setattr(program, "run", self._run)

    def _run(self, *command: str, input: bytes) -> None:
        assert command[0] == "wl-copy"
        self.clipboard = input

    def host_says(self, kind: int, second: int = 0, body: bytes = b"") -> None:
        self.daemon.sendall(self.header.pack(kind, 0, second, len(body)) + body)
        self.agent.on_messages()

    def told(self) -> tuple[int, int, bytes]:
        kind, _first, second, size = self.header.unpack(self.daemon.recv(self.header.size))
        return kind, second, self.daemon.recv(size) if size else b""

    def quiet(self) -> bool:
        self.daemon.settimeout(0.05)
        try:
            return self.daemon.recv(1) == b""
        except TimeoutError:
            return True
        finally:
            self.daemon.settimeout(1)


@pytest.fixture
def guest(program: ModuleType, monkeypatch: pytest.MonkeyPatch) -> Iterator[Guest]:
    guest = Guest(program, monkeypatch)
    yield guest
    guest.daemon.close()
    guest.agent.daemon.close()


def test_what_the_guest_copies_reaches_the_host(guest: Guest) -> None:
    guest.clipboard = "Été 1 €".encode()
    guest.agent.on_copy()
    assert guest.told() == (2, 0, TEXT)
    guest.host_says(3, 1)
    assert guest.told() == (4, 1, "Été 1 €".encode())
    # An image, copied meanwhile: the host is not left waiting.
    guest.clipboard = None
    guest.host_says(3, 1)
    assert guest.told() == (4, 0, b"")
    guest.agent.on_copy()
    assert guest.quiet()


def test_what_the_host_copies_reaches_the_guest_once(guest: Guest) -> None:
    guest.host_says(2, 0, TEXT)
    assert guest.told() == (3, 1, b"")
    guest.host_says(4, 1, "a\r\né\0".encode())
    assert guest.clipboard == "a\né".encode()
    guest.agent.on_copy()  # the change it made itself
    assert guest.quiet()
    guest.clipboard = b"b"
    guest.agent.on_copy()
    assert guest.told()[0] == 2


def test_messages_come_in_any_number_of_pieces(guest: Guest) -> None:
    body = "é".encode() * 2000
    message = guest.header.pack(4, 0, 1, len(body)) + body + guest.header.pack(2, 0, 0, 4) + TEXT
    for at in range(0, len(message), 700):
        guest.daemon.sendall(message[at : at + 700])
        guest.agent.on_messages()
    assert guest.clipboard == body
    assert guest.told()[0] == 3


def test_the_size_of_the_screen_is_told_when_it_changes(guest: Guest) -> None:
    guest.agent.tell_size()
    kind, _second, body = guest.told()
    assert (kind, struct.unpack("=5i", body)) == (0, (1280, 768, 0, 0, 0))
    guest.agent.tell_size()
    assert guest.quiet()
