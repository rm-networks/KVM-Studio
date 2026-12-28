"""The bridged network: a card of the computer joined to a virtual network.

Windows lets no program send frames of its own. Npcap, which the person installs
once from its own site, does it with a driver signed by Microsoft; KVM Studio
neither ships nor installs it. The card keeps its settings, its driver and its
address: nothing is changed on the computer, so nothing has to be put back.

It works in a process of its own, started next to the switch. It ends with it, so
it serves the VMs left running when KVM Studio is closed.
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import socket
import struct
import sys
import threading
import time
from collections.abc import Callable, Iterator
from ctypes import POINTER, byref, c_char_p, c_int, c_long, c_uint, c_void_p
from pathlib import Path
from typing import Protocol

from ..errors import BackendError, Denied, Failed, Unsupported
from . import local_socket

ETHERNET = 1
# A frame of an ordinary network, with its header.
MAX_FRAME = 1514
# The same with a VLAN tag: nothing longer leaves.
LONGEST = MAX_FRAME + 4
# What is taken from the switch at once, and leaves together.
CHUNK = 256 * 1024
# What a card may hand over at once (see segments).
SNAP = 65535 + 14
BUFFER = 8 * 1024 * 1024
# How long a read waits before it looks around again.
TICK_MS = 500
RETRY_S = 2.0
CONNECT_S = 10.0
# More cards than a switch has: a VM that makes addresses up fills no memory.
MAX_CARDS = 64
_ERRORS = 256
_FIN_PSH = 0x09


class _Header(ctypes.Structure):
    _fields_ = [("s", c_long), ("us", c_long), ("caplen", c_uint), ("len", c_uint)]


class _Program(ctypes.Structure):
    _fields_ = [("length", c_uint), ("instructions", c_void_p)]


class _Queue(ctypes.Structure):
    _fields_ = [("room", c_uint), ("used", c_uint), ("buffer", c_void_p)]


class Card(Protocol):
    def read(self) -> bytes | None:
        """The next frame, None when nothing came for a while."""

    def send(self, frames: list[bytes]) -> None: ...

    def listen_for(self, addresses: set[bytes]) -> None:
        """The cards of the VMs: frames for them, and for everyone, are read."""

    def close(self) -> None: ...


def device_name(adapter: str) -> str:
    """The name Npcap gives to a card (Adapter.id)."""
    return rf"\Device\NPF_{adapter}"


def available() -> None:
    """Raise what the person has to install, when it is missing."""
    _library()


def _library() -> ctypes.CDLL:
    if sys.platform == "win32":
        from .win32 import system_program

        # Its own folder and no other: a library of that name found elsewhere is not it.
        folder = system_program("Npcap")
        if not (folder / "wpcap.dll").is_file():
            raise Unsupported("net.needs_npcap", "Npcap is not installed")
        with os.add_dll_directory(str(folder)):
            library = ctypes.CDLL(str(folder / "wpcap.dll"))
    else:  # the tests
        try:
            library = ctypes.CDLL("libpcap.so.1")
        except OSError as exc:
            raise Unsupported("net.needs_npcap", str(exc)) from exc
    library.pcap_create.restype = c_void_p
    library.pcap_create.argtypes = [c_char_p, c_char_p]
    for name in ("set_snaplen", "set_promisc", "set_timeout", "set_immediate_mode",
                 "set_buffer_size"):  # fmt: skip
        getattr(library, f"pcap_{name}").argtypes = [c_void_p, c_int]
    for name in ("activate", "datalink"):
        getattr(library, f"pcap_{name}").argtypes = [c_void_p]
    library.pcap_geterr.restype = c_char_p
    library.pcap_geterr.argtypes = [c_void_p]
    library.pcap_close.argtypes = [c_void_p]
    library.pcap_close.restype = None
    library.pcap_compile.argtypes = [c_void_p, POINTER(_Program), c_char_p, c_int, c_uint]
    library.pcap_setfilter.argtypes = [c_void_p, POINTER(_Program)]
    library.pcap_freecode.argtypes = [POINTER(_Program)]
    library.pcap_freecode.restype = None
    library.pcap_next_ex.argtypes = [c_void_p, POINTER(POINTER(_Header)), POINTER(c_void_p)]
    library.pcap_sendpacket.argtypes = [c_void_p, c_char_p, c_int]
    if sys.platform == "win32":
        library.pcap_sendqueue_alloc.restype = POINTER(_Queue)
        library.pcap_sendqueue_alloc.argtypes = [c_uint]
        library.pcap_sendqueue_queue.argtypes = [POINTER(_Queue), POINTER(_Header), c_char_p]
        library.pcap_sendqueue_transmit.restype = c_uint
        library.pcap_sendqueue_transmit.argtypes = [c_void_p, POINTER(_Queue), c_int]
        library.pcap_sendqueue_destroy.argtypes = [POINTER(_Queue)]
        library.pcap_sendqueue_destroy.restype = None
    return library


class PcapCard:
    def __init__(self, device: str, own: bytes) -> None:
        """Open a card; own is its address, which no VM may take."""
        self._own = own
        self._pcap = pcap = _library()
        errors = ctypes.create_string_buffer(_ERRORS)
        handle = pcap.pcap_create(device.encode(), errors)
        if not handle:
            raise Failed("net.card_closed", errors.value.decode(errors="replace"))
        self._handle: int | None = handle
        try:
            for option, value in (
                ("snaplen", SNAP),
                ("promisc", 1),
                ("timeout", TICK_MS),
                ("immediate_mode", 1),
                ("buffer_size", BUFFER),
            ):
                getattr(pcap, f"pcap_set_{option}")(handle, value)
            if pcap.pcap_activate(handle) < 0:
                # Npcap can be installed for the administrators only.
                raise Denied("net.card_closed", self._error())
            if pcap.pcap_datalink(handle) != ETHERNET:
                raise Failed("net.card_closed", "This card does not carry Ethernet frames")
            self.listen_for(set())
        except BaseException:
            self.close()
            raise

    def _error(self) -> str:
        return str(self._pcap.pcap_geterr(self._handle).decode(errors="replace"))

    def listen_for(self, addresses: set[bytes]) -> None:
        cards = sorted(a.hex(":") for a in addresses)
        # What the computer and the VMs send themselves is read too, unless refused.
        sent = " or ".join(f"ether src {a}" for a in [self._own.hex(":"), *cards])
        wanted = " or ".join(["ether multicast", *(f"ether dst {a}" for a in cards)])
        self.take(f"not ({sent}) and ({wanted})")

    def take(self, wanted: str) -> None:
        """Only these frames are read (in the words of tcpdump)."""
        program = _Program()
        text = wanted.encode()
        if self._pcap.pcap_compile(self._handle, byref(program), text, 1, 0xFFFFFFFF) != 0:
            raise Failed("net.card_closed", self._error())
        try:
            if self._pcap.pcap_setfilter(self._handle, byref(program)) != 0:
                raise Failed("net.card_closed", self._error())
        finally:
            self._pcap.pcap_freecode(byref(program))

    def read(self) -> bytes | None:
        header, data = POINTER(_Header)(), c_void_p()
        got = self._pcap.pcap_next_ex(self._handle, byref(header), byref(data))
        if got == 0:
            return None
        if got < 0 or data.value is None:
            raise OSError(self._error())
        return ctypes.string_at(data.value, header.contents.caplen)

    def send(self, frames: list[bytes]) -> None:
        # Refused while the cable is out: lost, as on any network.
        if sys.platform != "win32" or len(frames) == 1:
            for frame in frames:
                self._pcap.pcap_sendpacket(self._handle, frame, len(frame))
            return
        # Each call goes down to the driver and waits: one for all is several times faster.
        room = sum(len(f) + ctypes.sizeof(_Header) for f in frames)
        together = self._pcap.pcap_sendqueue_alloc(room)
        if not together:
            return
        try:
            for frame in frames:
                header = _Header(0, 0, len(frame), len(frame))
                self._pcap.pcap_sendqueue_queue(together, byref(header), frame)
            self._pcap.pcap_sendqueue_transmit(self._handle, together, 0)
        finally:
            self._pcap.pcap_sendqueue_destroy(together)

    def close(self) -> None:
        handle, self._handle = self._handle, None
        if handle is not None:
            self._pcap.pcap_close(handle)


def checksum(*parts: bytes) -> bytes:
    """The checksum of IP and TCP."""
    data = b"".join(parts)
    if len(data) % 2:
        data += b"\0"
    return struct.pack("!H", 0xFFFF - int.from_bytes(data, "big") % 0xFFFF)


def segments(frame: bytes) -> list[bytes]:
    """The frame as it was on the cable.

    Some cards join the segments of a TCP connection they receive, which the
    computer likes and the card of a VM does not take.
    """
    if len(frame) <= MAX_FRAME:
        return [frame]
    v4 = frame[12:14] == b"\x08\x00" and frame[23] == 6
    if not v4 and not (frame[12:14] == b"\x86\xdd" and frame[20] == 6):
        return [frame]
    ip_end = 14 + ((frame[14] & 15) * 4 if v4 else 40)
    tcp_end = ip_end + (frame[ip_end + 12] >> 4) * 4
    head, ip, tcp = frame[:14], frame[14:ip_end], frame[ip_end:tcp_end]
    # The two lengths say where the data ends, unless the card left them out.
    size = int.from_bytes(ip[2:4] if v4 else ip[4:6], "big")
    end = 14 + size if v4 else ip_end + size
    data = frame[tcp_end : end if size else None]
    room = MAX_FRAME - tcp_end
    number, sequence = int.from_bytes(ip[4:6], "big"), int.from_bytes(tcp[4:8], "big")
    out = []
    for at in range(0, len(data), room):
        part = data[at : at + room]
        length = len(tcp) + len(part)
        if v4:
            total = struct.pack("!HH", len(ip) + length, (number + at // room) & 0xFFFF)
            new_ip = ip[:2] + total + ip[6:10] + b"\0\0" + ip[12:]
            new_ip = new_ip[:10] + checksum(new_ip) + new_ip[12:]
            ends = ip[12:20]
        else:
            new_ip = ip[:4] + struct.pack("!H", length) + ip[6:]
            ends = ip[8:40]
        flags = tcp[13] if at + room >= len(data) else tcp[13] & ~_FIN_PSH
        new_tcp = tcp[:4] + struct.pack("!I", (sequence + at) & 0xFFFFFFFF) + tcp[8:13]
        new_tcp += bytes([flags]) + tcp[14:16]
        check = checksum(ends, struct.pack("!II", 6, length), new_tcp, b"\0\0", tcp[18:], part)
        out.append(head + new_ip + new_tcp + check + tcp[18:] + part)
    return out


def batches(receive: Callable[[int], bytes]) -> Iterator[list[bytes]]:
    """The frames of the switch, those that came together; ends with the switch."""
    held = b""
    while data := receive(CHUNK):
        held += data
        frames, at = [], 0
        while len(held) >= (start := at + 4):
            end = start + int.from_bytes(held[at:start], "big")
            if end - start > SNAP:
                return  # this is no switch any more
            if len(held) < end:
                break
            frames.append(held[start:end])
            at = end
        held = held[at:]
        yield frames


class Wire:
    """Carries frames between a card and the switch, until the switch hangs up."""

    def __init__(self, open_card: Callable[[], Card], own: bytes) -> None:
        self._open = open_card
        self._own = own
        self._card: Card | None = None
        self._cards: set[bytes] = set()
        # The card is never closed under a thread that uses it.
        self._lock = threading.Lock()

    def from_switch(self, receive: Callable[[int], bytes]) -> None:
        """Pass on what the VMs send; returns when the switch is gone."""
        for frames in batches(receive):
            if frames := [f for f in frames if self._allowed(f)]:
                self._send(frames)

    def _allowed(self, frame: bytes) -> bool:
        # A VM that took the address of the computer would cut it off.
        return 14 <= len(frame) <= LONGEST and frame[6:12] != self._own and not frame[6] & 1

    def _send(self, frames: list[bytes]) -> None:
        with self._lock:
            new = {f[6:12] for f in frames} - self._cards
            if new and len(self._cards) < MAX_CARDS:
                self._cards.update(sorted(new)[: MAX_CARDS - len(self._cards)])
                if self._card is not None:
                    self._card.listen_for(self._cards)
            if self._card is not None:
                self._card.send(frames)

    def from_card(self, write: Callable[[bytes], None]) -> None:
        """Pass on what the network sends; returns when the switch is gone."""
        while True:
            try:
                card = self._open()
                with self._lock:
                    card.listen_for(self._cards)
                    self._card = card
            except BackendError:
                # Taken out, or its driver restarts: it may come back.
                time.sleep(RETRY_S)
                continue
            try:
                while True:
                    frame = card.read()
                    for part in segments(frame) if frame else []:
                        try:
                            write(struct.pack("!I", len(part)) + part)
                        except OSError:
                            return
            except OSError:
                time.sleep(RETRY_S)
            finally:
                with self._lock:
                    self._card = None
                    card.close()


def check(device: str, own: bytes) -> None:
    """Whether the card can be used: raises what the person is to know."""
    PcapCard(device, own).close()


def command(path: Path, device: str, own: bytes) -> list[str]:
    program = f"import sys; from {__name__} import main; main(sys.argv[1:])"
    return [sys.executable, "-P", "-c", program, str(path), device, own.hex()]


def connect(path: Path) -> socket.socket:
    """The end of the switch that waits for us."""
    deadline = time.monotonic() + CONNECT_S
    while True:
        try:
            return local_socket.connect(path)
        except OSError:
            # QEMU listens a little after it says so.
            if time.monotonic() > deadline:
                raise
            time.sleep(0.05)


def main(arguments: list[str]) -> None:
    path, device, own = Path(arguments[0]), arguments[1], bytes.fromhex(arguments[2])
    sock = connect(path)
    wire = Wire(lambda: PcapCard(device, own), own)
    threading.Thread(target=wire.from_card, args=(sock.sendall,), daemon=True).start()
    with contextlib.suppress(OSError):
        wire.from_switch(sock.recv)
