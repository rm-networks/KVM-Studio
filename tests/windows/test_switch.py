"""The virtual switch, with real QEMU processes and Ethernet frames."""

from __future__ import annotations

import contextlib
import ipaddress
import os
import shutil
import socket
import struct
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from kvmstudio.backend import Conflict, Failed
from kvmstudio.backend.windows import local_socket
from kvmstudio.backend.windows.command import Sockets
from kvmstudio.backend.windows.switch import Forward, Switch, Uplink

QEMU = shutil.which("qemu-system-x86_64")
# What the QEMU of the Windows version adds: also in a build for Linux, named by this variable.
OURS = sys.platform == "win32" or bool(os.environ.get("KVMSTUDIO_OWN_QEMU"))
needs_ours = pytest.mark.skipif(not OURS, reason="added to the QEMU of the Windows version")
pytestmark = pytest.mark.skipif(QEMU is None, reason="QEMU is not installed")

A, B = "52:54:00:00:00:0a", "52:54:00:00:00:0b"
BROADCAST = b"\xff" * 6
NET = ipaddress.IPv4Network("192.168.108.0/24")


def _options(data: bytes) -> dict[int, bytes]:
    found, at = {}, 0
    while at < len(data) and data[at] != 255:
        if data[at] == 0:
            at += 1
            continue
        found[data[at]] = data[at + 2 : at + 2 + data[at + 1]]
        at += 2 + data[at + 1]
    return found


class Cable:
    """What the card of a VM does: frames, each after its length."""

    def __init__(self, folder: Path, mac: str) -> None:
        self.mac = bytes.fromhex(mac.replace(":", ""))
        # QEMU starts to listen a little after it says so; a VM tries again too.
        deadline = time.monotonic() + 5
        while True:
            try:
                self.sock = local_socket.connect(Sockets(folder, "").card(mac), timeout=5)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.05)

    def send(self, frame: bytes) -> None:
        self.sock.sendall(struct.pack("!I", len(frame)) + frame)

    def reaches(self, other: Cable, frame: bytes) -> bool:
        """Sent until it arrives: the switch may still be taking the other card in."""
        other.sock.settimeout(0.5)
        try:
            for _ in range(20):
                self.send(frame)
                with contextlib.suppress(TimeoutError):
                    return other.receive() == frame
        finally:
            other.sock.settimeout(5)
        return False

    def _exactly(self, count: int) -> bytes:
        data = b""
        while len(data) < count:
            chunk = self.sock.recv(count - len(data))
            assert chunk, "the switch hung up"
            data += chunk
        return data

    def receive(self) -> bytes:
        return self._exactly(struct.unpack("!I", self._exactly(4))[0])

    def hears_nothing(self) -> bool:
        self.sock.settimeout(0.3)
        try:
            self.receive()
        except TimeoutError:
            return True
        finally:
            self.sock.settimeout(5)
        return False

    def dhcp_offer(self) -> str | None:
        """The address a DHCP server offers, None without one."""
        said = self.dhcp()
        return said[0] if said else None

    def dhcp(self) -> tuple[str, str | None, str | None] | None:
        """The same, with the gateway and the name given."""
        bootp = struct.pack("!BBBBIHH16x", 1, 1, 6, 0, 7, 0, 0x8000) + self.mac.ljust(16, b"\0")
        bootp += bytes(192) + b"\x63\x82\x53\x63" + b"\x35\x01\x01\xff"
        udp = struct.pack("!HHHH", 68, 67, 8 + len(bootp), 0) + bootp
        head = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), 0, 0, 64, 17, 0,
                           bytes(4), b"\xff" * 4)  # fmt: skip
        total = sum(struct.unpack("!10H", head))
        while total >> 16:
            total = (total & 0xFFFF) + (total >> 16)
        head = head[:10] + struct.pack("!H", ~total & 0xFFFF) + head[12:]
        self.send(BROADCAST + self.mac + b"\x08\x00" + head + udp)
        self.sock.settimeout(2)
        try:
            while True:
                frame = self.receive()
                # The answers are for everyone: this one names its card.
                if (
                    frame[12:14] == b"\x08\x00"
                    and frame[34:36] == b"\0\x43"
                    and frame[42 + 28 : 42 + 34] == self.mac
                ):
                    given = str(ipaddress.IPv4Address(frame[42 + 16 : 42 + 20]))
                    options = _options(frame[42 + 240 :])
                    gateway = options.get(3)
                    name = options.get(12)
                    return (
                        given,
                        str(ipaddress.IPv4Address(gateway)) if gateway else None,
                        name.decode() if name else None,
                    )
        except TimeoutError:
            return None
        finally:
            self.sock.settimeout(5)


def uplink(*, isolated: bool = False) -> Uplink:
    return Uplink(NET, NET[1], NET[2], NET[128], isolated)


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return tmp_path


def start(folder: Path, name: str, up: Uplink | None) -> Switch:
    return Switch.start(str(QEMU), folder / name, folder / f"{name}.log", up)


@pytest.fixture
def nat(folder: Path) -> Iterator[Switch]:
    switch = start(folder, "nat", uplink())
    yield switch
    switch.stop()


def test_two_vms_of_a_network_reach_each_other(folder: Path, nat: Switch) -> None:
    nat.plug(A)
    nat.plug(B)
    a, b = Cable(folder, A), Cable(folder, B)
    frame = b.mac + a.mac + b"\x88\xb5" + b"hello".ljust(46, b"\0")
    assert a.reaches(b, frame)


def checksum(data: bytes) -> bytes:
    total = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return struct.pack("!H", ~total & 0xFFFF)


def tcp_syn(sender: Cable, receiver: Cable, source: bytes, target: bytes, port: int) -> bytes:
    tcp = struct.pack("!HHIIBBHHH", 40000, port, 1, 0, 0x50, 2, 64240, 0, 0)
    pseudo = source + target + struct.pack("!HH", 6, len(tcp))
    tcp = tcp[:16] + checksum(pseudo + tcp) + tcp[18:]
    head = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 40, 1, 0, 64, 6, 0, source, target)
    head = head[:10] + checksum(head) + head[12:]
    return (receiver.mac + sender.mac + b"\x08\x00" + head + tcp).ljust(60, b"\0")


@needs_ours
def test_the_gateway_leaves_two_vms_alone(folder: Path) -> None:
    """It used to open their connections a second time, from this computer."""
    net = ipaddress.IPv4Network("127.77.0.0/24")  # the address of the other VM is here too
    switch = start(folder, "loop", Uplink(net, net[1], net[2], net[128], False))
    try:
        with socket.create_server((str(net[131]), 0)) as here:
            here.settimeout(5)
            switch.plug(A)
            switch.plug(B)
            a, b = Cable(folder, A), Cable(folder, B)
            syn = tcp_syn(a, b, net[130].packed, net[131].packed, here.getsockname()[1])
            assert a.reaches(b, syn)
            with pytest.raises(TimeoutError):
                here.accept()
    finally:
        switch.stop()


@needs_ours
def test_a_host_only_network_does_not_refuse_what_its_vms_say(folder: Path) -> None:
    switch = start(folder, "alone", uplink(isolated=True))
    try:
        switch.plug(A)
        switch.plug(B)
        a, b = Cable(folder, A), Cable(folder, B)
        assert a.reaches(b, tcp_syn(a, b, NET[130].packed, NET[131].packed, 445))
        assert a.hears_nothing()
    finally:
        switch.stop()


def test_a_card_is_plugged_while_another_vm_talks(folder: Path, nat: Switch) -> None:
    nat.plug(A)
    a = Cable(folder, A)
    frame = BROADCAST + a.mac + b"\x88\xb5" + bytes(46)
    over = threading.Event()

    def talk() -> None:
        with contextlib.suppress(OSError):
            while not over.is_set():
                a.send(frame)

    talking = threading.Thread(target=talk)
    talking.start()
    try:
        for _ in range(60):
            nat.unplug(B)
            nat.plug(B)
        assert Cable(folder, B).receive() == frame
    finally:
        over.set()
        talking.join()


def test_dhcp_gives_the_first_address_of_the_range(folder: Path, nat: Switch) -> None:
    nat.plug(A)
    assert Cable(folder, A).dhcp_offer() == "192.168.108.128"


def test_a_card_that_cannot_listen_is_told(folder: Path, nat: Switch) -> None:
    Sockets(folder, "").card(A).mkdir()
    with pytest.raises(Failed):
        nat.plug(A)
    nat.plug(B)
    assert Cable(folder, B).dhcp_offer() == "192.168.108.128"


def test_a_network_without_address_gives_none(folder: Path) -> None:
    switch = start(folder, "bare", None)
    try:
        switch.plug(A)
        assert Cable(folder, A).dhcp_offer() is None
    finally:
        switch.stop()


def test_networks_do_not_see_each_other(folder: Path, nat: Switch) -> None:
    other = start(folder, "other", None)
    try:
        nat.plug(A)
        other.plug(B)
        a, b = Cable(folder, A), Cable(folder, B)
        a.send(BROADCAST + a.mac + b"\x88\xb5" + bytes(46))
        assert b.hears_nothing()
    finally:
        other.stop()


def test_a_card_moves_to_another_network(folder: Path, nat: Switch) -> None:
    other = start(folder, "other", None)
    try:
        nat.plug(A)
        other.plug(B)
        nat.unplug(A)
        other.plug(A)
        a, b = Cable(folder, A), Cable(folder, B)
        frame = BROADCAST + a.mac + b"\x88\xb5" + bytes(46)
        assert a.reaches(b, frame)
    finally:
        other.stop()


def test_the_switch_outlives_the_application(folder: Path) -> None:
    switch = start(folder, "nat", uplink())
    switch.plug(A)
    switch.release()
    found = Switch.find(folder / "nat")
    assert found is not None
    assert Cable(folder, A).dhcp_offer() == "192.168.108.128"
    found.stop()
    assert Switch.find(folder / "nat") is None


def test_a_forwarded_port_opens_and_closes(nat: Switch) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    rule = Forward("tcp", "127.0.0.1", port, "192.168.108.128", 22)
    nat.forward(rule)
    socket.create_connection(("127.0.0.1", port), timeout=5).close()
    with pytest.raises(Conflict):
        nat.forward(rule)
    nat.unforward(rule)
    with pytest.raises((ConnectionRefusedError, FileNotFoundError)):
        socket.create_connection(("127.0.0.1", port), timeout=5)


def tagged(frame: bytes, vlan: int) -> bytes:
    return frame[:12] + struct.pack("!HH", 0x8100, vlan) + frame[12:]


@needs_ours
def test_the_vlans_of_a_network_are_apart(folder: Path) -> None:
    """The rules of a bridge of Linux: one VLAN without a tag, or several with it."""
    ten, also_ten, twenty, trunk, none = (f"52:54:00:00:01:0{n}" for n in range(5))
    vlans = {ten: (10,), also_ten: (10,), twenty: (20,), trunk: (10, 20), none: ()}
    switch = Switch.start(str(QEMU), folder / "v", folder / "v.log", uplink(), filtered=True)
    try:
        for mac, own in vlans.items():
            switch.plug(mac, own)
        cables = {mac: Cable(folder, mac) for mac in vlans}
        plain = {
            mac: BROADCAST + cable.mac + b"\x88\xb5" + bytes([n] * 50)
            for n, (mac, cable) in enumerate(cables.items())
        }
        # Each is there once its frame went somewhere.
        assert cables[ten].reaches(cables[also_ten], plain[ten])
        assert cables[trunk].receive() == tagged(plain[ten], 10)
        for mac in (twenty, none):
            assert cables[mac].hears_nothing()
        cables[twenty].send(plain[twenty])
        assert cables[trunk].receive() == tagged(plain[twenty], 20)
        cables[trunk].send(tagged(plain[trunk], 20))
        assert cables[twenty].receive() == plain[trunk]
        # Without a tag, or with one that is not its own, a frame goes nowhere.
        cables[trunk].send(plain[trunk])
        cables[trunk].send(tagged(plain[trunk], 30))
        cables[ten].send(tagged(plain[ten], 20))
        cables[none].send(tagged(plain[none], 10))
        for cable in cables.values():
            assert cable.hears_nothing()
        # This computer serves the cards that have no VLAN, and no other.
        assert cables[none].dhcp_offer() == str(NET[128])
        assert cables[ten].dhcp_offer() is None
        # Changed while the VM runs, which notices nothing.
        while not cables[also_ten].hears_nothing():
            pass
        switch.set_vlans(also_ten, (20,))
        cables[twenty].send(plain[twenty])
        assert cables[also_ten].receive() == plain[twenty]
    finally:
        switch.stop()
