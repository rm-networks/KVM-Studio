"""The routed network: a router between a virtual network and the one of the computer.

Windows has no such router that a program may turn on for one network only. This one
sends and takes frames under the address of the card of the computer, through Npcap
(see wire.py): nothing is translated, so the VMs are reached at their own addresses by
whoever has a route to them through this computer. Windows sees these frames too, and
leaves them alone: they are for none of its addresses.

What the computer and a VM say to one another goes through the router of the network,
as Windows hears nothing of what leaves by its own card.

It works in a process of its own, which ends with the switch.
"""

from __future__ import annotations

import contextlib
import ipaddress
import struct
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..errors import BackendError
from . import wire
from .wire import MAX_FRAME, RETRY_S, PcapCard, checksum

BROADCAST = b"\xff" * 6
IP, ARP = b"\x08\x00", b"\x08\x06"
ICMP = 1
# How long an address is known without asking again.
KNOWN_S = 120.0
ASK_AGAIN_S = 1.0
# What waits for an address that does not answer, and how many of those.
MAX_WAITING, MAX_ASKED = 32, 256
# How often the way out of the computer is looked at again.
LOOK_S = 5.0


@dataclass(frozen=True, slots=True)
class Lan:
    """The card this computer reaches the outside with."""

    device: str
    mac: bytes
    interface: ipaddress.IPv4Interface
    gateway: ipaddress.IPv4Address


@dataclass(slots=True)
class Neighbours:
    """Who has which address on one side."""

    mac: bytes
    known: dict[bytes, tuple[bytes, float]] = field(default_factory=dict)
    waiting: dict[bytes, tuple[float, list[bytes]]] = field(default_factory=dict)

    def learn(self, address: bytes, mac: bytes) -> list[bytes]:
        """What waited for this address, ready to leave."""
        self.known[address] = (mac, time.monotonic())
        _asked, frames = self.waiting.pop(address, (0.0, []))
        return [mac + f[6:] for f in frames]

    def towards(self, address: bytes, sender: bytes, frame: bytes) -> list[bytes]:
        """The frame for its neighbour, or the question that finds it."""
        now = time.monotonic()
        found = self.known.get(address)
        if found is not None and now - found[1] < KNOWN_S:
            return [found[0] + frame[6:]]
        asked, frames = self.waiting.get(address, (0.0, []))
        if not frames and len(self.waiting) >= MAX_ASKED:
            self.waiting.clear()
        if len(frames) < MAX_WAITING:
            frames.append(frame)
        if now - asked < ASK_AGAIN_S:
            self.waiting[address] = (asked, frames)
            return []
        self.waiting[address] = (now, frames)
        return [arp(1, self.mac, sender, bytes(6), address, BROADCAST)]


def arp(kind: int, mac: bytes, address: bytes, to_mac: bytes, to: bytes, dest: bytes) -> bytes:
    body = struct.pack("!HHBBH", 1, 0x0800, 6, 4, kind) + mac + address + to_mac + to
    return (dest + mac + ARP + body).ljust(60, b"\0")


def packet(source: bytes, dest: bytes, protocol: int, data: bytes) -> bytes:
    head = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(data), 0, 0, 64, protocol, 0,
                       source, dest)  # fmt: skip
    return head[:10] + checksum(head) + head[12:] + data


def _icmp(kind: int, code: int, rest: bytes) -> bytes:
    said = struct.pack("!BBH", kind, code, 0) + rest
    return said[:2] + checksum(said) + said[4:]


class Router:
    def __init__(self, mac: bytes, interface: ipaddress.IPv4Interface) -> None:
        """mac, interface: those of the gateway of the VMs."""
        self._mac = mac
        self._net = interface.network
        self._own = interface.ip.packed
        self._vms = Neighbours(mac)
        self._outside = Neighbours(b"")
        self._lan: Lan | None = None
        self._lock = threading.Lock()

    def set_lan(self, lan: Lan | None) -> None:
        with self._lock:
            if lan != self._lan:
                self._lan = lan
                self._outside = Neighbours(lan.mac if lan else b"")

    def filter(self, lan: Lan) -> str:
        """The frames of the card this router takes."""
        return f"ether dst {lan.mac.hex(':')} and (arp or ip dst net {self._net})"

    def _in_net(self, address: bytes) -> bool:
        return ipaddress.IPv4Address(address) in self._net

    def from_vm(self, frame: bytes) -> tuple[list[bytes], list[bytes]]:
        """What a frame of a VM becomes: for the VMs, and for the network."""
        with self._lock:
            if not 34 <= len(frame) <= MAX_FRAME:
                return [], []
            if frame[12:14] == ARP:
                return self._arp_of_vm(frame), []
            source, dest = frame[26:30], frame[30:34]
            if frame[12:14] != IP or frame[:6] != self._mac or not self._in_net(source):
                return [], []
            # A VM that talks is a VM whose card is known.
            self._vms.known[source] = (frame[6:12], time.monotonic())
            if dest == self._own:
                return self._answer(frame), []
            address = ipaddress.IPv4Address(dest)
            if address in self._net or address.is_multicast or dest == b"\xff" * 4:
                return [], []
            if frame[22] <= 1:
                return self._refusal(frame, 11, 0), []
            lan = self._lan
            if lan is None:
                return self._refusal(frame, 3, 0), []
            near = address in lan.interface.network and address != lan.interface.ip
            hop = dest if near else lan.gateway.packed
            out = self._outside.towards(hop, lan.interface.ip.packed, _forwarded(frame, lan.mac))
            return [], out

    def from_lan(self, frame: bytes) -> tuple[list[bytes], list[bytes]]:
        """What a frame of the network becomes: for the VMs, and for the network."""
        with self._lock:
            lan = self._lan
            if lan is None or len(frame) < 34:
                return [], []
            if frame[12:14] == ARP:
                sender, address = frame[22:28], frame[28:32]
                # Only what was asked: nobody changes a known address by himself.
                if frame[20:22] == b"\0\2" and address in self._outside.waiting:
                    return [], self._outside.learn(address, sender)
                return [], []
            dest = frame[30:34]
            if frame[12:14] != IP or frame[:6] != lan.mac or not self._in_net(dest):
                return [], []
            if dest == self._own:
                return [], [f[:6] + lan.mac + f[12:] for f in self._answer(frame)]
            if frame[22] <= 1 or dest in (
                self._net.network_address.packed,
                self._net.broadcast_address.packed,
            ):
                return [], []
            sent = [_forwarded(part, self._mac) for part in wire.segments(frame)]
            return [f for one in sent for f in self._vms.towards(dest, self._own, one)], []

    def _arp_of_vm(self, frame: bytes) -> list[bytes]:
        mac, address = frame[22:28], frame[28:32]
        if not self._in_net(address):
            return []
        out = self._vms.learn(address, mac)
        if frame[20:22] == b"\0\1" and frame[38:42] == self._own:
            out.append(arp(2, self._mac, self._own, mac, address, mac))
        return out

    def _answer(self, frame: bytes) -> list[bytes]:
        """The gateway only answers a ping."""
        at = 14 + (frame[14] & 15) * 4
        whole = int.from_bytes(frame[20:22], "big") == 0
        end = 14 + int.from_bytes(frame[16:18], "big")
        if frame[23] != ICMP or not whole or frame[at : at + 1] != b"\x08":
            return []
        said = packet(self._own, frame[26:30], ICMP, _icmp(0, 0, frame[at + 4 : end]))
        return [frame[6:12] + self._mac + IP + said]

    def _refusal(self, frame: bytes, kind: int, code: int) -> list[bytes]:
        if frame[23] == ICMP:  # never an error about an error
            at = 14 + (frame[14] & 15) * 4
            if frame[at : at + 1] not in (b"\x08", b"\0"):
                return []
        start = frame[14 : 14 + (frame[14] & 15) * 4 + 8]
        said = packet(self._own, frame[26:30], ICMP, _icmp(kind, code, bytes(4) + start))
        return [frame[6:12] + self._mac + IP + said]


def _forwarded(frame: bytes, mac: bytes) -> bytes:
    """The packet one hop further, from this card; whose card it is for comes later."""
    size = (frame[14] & 15) * 4
    head = frame[14 : 14 + size]
    head = head[:8] + bytes([head[8] - 1]) + head[9:10] + b"\0\0" + head[12:]
    head = head[:10] + checksum(head) + head[12:]
    return bytes(6) + mac + IP + head + frame[14 + size :]


class Ferry:
    """The router at work, between the switch and the card."""

    def __init__(
        self, router: Router, lan: Callable[[], Lan | None], write: Callable[[bytes], None]
    ) -> None:
        self._router = router
        self._lan = lan
        self._write = write
        self._card: PcapCard | None = None
        self._lock = threading.Lock()
        self._writing = threading.Lock()

    def _give(self, to_vms: list[bytes], to_lan: list[bytes]) -> None:
        if to_vms:
            with self._writing:
                self._write(b"".join(struct.pack("!I", len(f)) + f for f in to_vms))
        if to_lan:
            with self._lock:
                if self._card is not None:
                    self._card.send(to_lan)

    def from_switch(self, receive: Callable[[int], bytes]) -> None:
        for frames in wire.batches(receive):
            to_vms: list[bytes] = []
            to_lan: list[bytes] = []
            for frame in frames:
                back, out = self._router.from_vm(frame)
                to_vms += back
                to_lan += out
            self._give(to_vms, to_lan)

    def from_lan(self) -> None:
        """Follows the computer from one network to another; ends with the switch."""
        while True:
            lan = self._lan()
            self._router.set_lan(lan)
            if lan is None:
                time.sleep(RETRY_S)
                continue
            try:
                card = PcapCard(lan.device, lan.mac)
                card.take(self._router.filter(lan))
            except BackendError:
                time.sleep(RETRY_S)
                continue
            with self._lock:
                self._card = card
            try:
                self._read(card, lan)
            finally:
                with self._lock:
                    self._card = None
                    card.close()

    def _read(self, card: PcapCard, lan: Lan) -> None:
        looked = time.monotonic()
        while True:
            try:
                frame = card.read()
            except OSError:
                time.sleep(RETRY_S)
                return
            if frame:
                self._give(*self._router.from_lan(frame))
            if time.monotonic() - looked > LOOK_S:
                looked = time.monotonic()
                if self._lan() != lan:
                    return


def way_out() -> Lan | None:
    """The card of the default route of this computer, with its address there."""
    if sys.platform != "win32":
        return None  # the tests give their own
    from .win32 import Win32System

    system = Win32System()
    card = next((a for a in system.adapters() if a.default and a.connected), None)
    gateway = system.gateway()
    if card is None or gateway is None:
        return None
    hop = ipaddress.IPv4Address(gateway)
    for name, interface in system.addresses():
        if name == card.name and hop in interface.network:
            return Lan(wire.device_name(card.id), card.mac, interface, hop)
    return None


def gateway_mac(network: str) -> bytes:
    """An address of its own for the gateway of a network, the same each time."""
    # Not 52:55, which slirp takes for itself.
    return b"\x02\x4b\x53" + bytes.fromhex(network.replace("-", "")[-6:])


def command(socket: Path, mac: bytes, interface: ipaddress.IPv4Interface) -> list[str]:
    program = f"import sys; from {__name__} import main; main(sys.argv[1:])"
    return [sys.executable, "-P", "-c", program, str(socket), mac.hex(), str(interface)]


def main(arguments: list[str]) -> None:
    path, mac = Path(arguments[0]), bytes.fromhex(arguments[1])
    sock = wire.connect(path)
    line = Ferry(Router(mac, ipaddress.IPv4Interface(arguments[2])), way_out, sock.sendall)

    def listen() -> None:
        with contextlib.suppress(OSError):  # the switch is gone
            line.from_lan()

    threading.Thread(target=listen, daemon=True).start()
    with contextlib.suppress(OSError):
        line.from_switch(sock.recv)
