"""The router of the routed network, on frames as the VMs and the network send them."""

from __future__ import annotations

import ipaddress
import struct
import time

import pytest

from kvmstudio.backend.windows import router
from kvmstudio.backend.windows.router import ARP, BROADCAST, IP, Lan, Router, arp, packet
from kvmstudio.backend.windows.wire import checksum

GATEWAY = ipaddress.IPv4Interface("192.168.50.1/24")
GATEWAY_MAC = bytes.fromhex("024b53000001")
VM, VM_MAC = ipaddress.IPv4Address("192.168.50.10").packed, bytes.fromhex("525400000001")
HOST_MAC, BOX_MAC, PC_MAC = (bytes.fromhex(f"02000000000{n}") for n in (1, 2, 3))
PC = ipaddress.IPv4Address("192.0.2.30").packed
FAR = ipaddress.IPv4Address("203.0.113.9").packed
LAN = Lan(
    "card",
    HOST_MAC,
    ipaddress.IPv4Interface("192.0.2.20/24"),
    ipaddress.IPv4Address("192.0.2.1"),
)
OWN = GATEWAY.ip.packed


@pytest.fixture
def way() -> Router:
    made = Router(GATEWAY_MAC, GATEWAY)
    made.set_lan(LAN)
    return made


def adds_up(data: bytes) -> bool:
    return int.from_bytes(checksum(data), "big") % 0xFFFF == 0


def udp(source: bytes, dest: bytes, data: bytes = b"hello") -> bytes:
    return packet(source, dest, 17, struct.pack("!HHHH", 1000, 2000, 8 + len(data), 0) + data)


def from_vm(dest: bytes) -> bytes:
    return GATEWAY_MAC + VM_MAC + IP + udp(VM, dest)


def with_ttl(frame: bytes, ttl: int) -> bytes:
    head = frame[14:22] + bytes([ttl]) + frame[23:24] + b"\0\0" + frame[26:34]
    return frame[:14] + head[:10] + checksum(head) + head[12:] + frame[34:]


def test_the_gateway_of_the_vms_answers_for_its_address(way: Router) -> None:
    asked = arp(1, VM_MAC, VM, bytes(6), OWN, BROADCAST)
    [said], out = way.from_vm(asked)
    assert out == []
    assert (said[:6], said[6:12], said[12:14]) == (VM_MAC, GATEWAY_MAC, ARP)
    assert (said[20:22], said[22:28], said[28:32]) == (b"\0\2", GATEWAY_MAC, OWN)
    # It answers for nobody else.
    assert way.from_vm(arp(1, VM_MAC, VM, bytes(6), VM[:3] + b"\x0b", BROADCAST)) == ([], [])


@pytest.mark.parametrize(
    ("dest", "hop"),
    [(FAR, "192.0.2.1"), (PC, "192.0.2.30"), (LAN.interface.ip.packed, "192.0.2.1")],
    ids=["far", "neighbour", "this computer"],
)
def test_a_packet_leaves_once_its_neighbour_is_known(way: Router, dest: bytes, hop: str) -> None:
    address = ipaddress.IPv4Address(hop).packed
    back, [question] = way.from_vm(from_vm(dest))
    assert back == []
    assert (question[:6], question[12:14], question[38:42]) == (BROADCAST, ARP, address)
    assert way.from_vm(from_vm(dest)) == ([], []), "asked once a second, not at each packet"
    _, sent = way.from_lan(arp(2, BOX_MAC, address, HOST_MAC, LAN.interface.ip.packed, HOST_MAC))
    assert len(sent) == 2, "those that waited"
    for frame in sent:
        assert (frame[:6], frame[6:12]) == (BOX_MAC, HOST_MAC)
        assert (frame[26:30], frame[30:34]) == (VM, dest), "nothing is translated"
        assert frame[22] == 63
        assert adds_up(frame[14:34])
        assert frame[-5:] == b"hello"
    assert len(way.from_vm(from_vm(dest))[1]) == 1


def test_an_answer_nobody_asked_for_changes_nothing(way: Router) -> None:
    way.from_lan(arp(2, PC_MAC, LAN.gateway.packed, HOST_MAC, LAN.interface.ip.packed, HOST_MAC))
    [question] = way.from_vm(from_vm(FAR))[1]
    assert question[12:14] == ARP


def test_what_comes_from_the_network_reaches_the_vm(way: Router) -> None:
    frame = HOST_MAC + BOX_MAC + IP + udp(FAR, VM)
    [question], out = way.from_lan(frame)
    assert (question[12:14], question[38:42], out) == (ARP, VM, [])
    [given], _ = way.from_vm(arp(2, VM_MAC, VM, GATEWAY_MAC, OWN, GATEWAY_MAC))
    assert (given[:6], given[6:12], given[22]) == (VM_MAC, GATEWAY_MAC, 63)
    assert (given[26:30], given[30:34]) == (FAR, VM)
    # What is for this computer, or for another network, is not for the VMs.
    assert way.from_lan(HOST_MAC + BOX_MAC + IP + udp(FAR, PC)) == ([], [])
    assert way.from_lan(HOST_MAC + BOX_MAC + IP + udp(FAR, VM[:3] + b"\xff")) == ([], [])


def test_a_ping_of_the_gateway(way: Router) -> None:
    echo = b"\x08\0\0\0" + b"\0\1\0\1" + b"data"
    echo = echo[:2] + checksum(echo) + echo[4:]
    [said], _ = way.from_vm(GATEWAY_MAC + VM_MAC + IP + packet(VM, OWN, 1, echo))
    assert (said[:6], said[26:30], said[30:34]) == (VM_MAC, OWN, VM)
    assert said[34:36] == b"\0\0"
    assert adds_up(said[34:])
    assert said[38:] == echo[4:]
    _, [out] = way.from_lan(HOST_MAC + BOX_MAC + IP + packet(FAR, OWN, 1, echo))
    assert (out[:6], out[6:12], out[30:34]) == (BOX_MAC, HOST_MAC, FAR)


def test_a_packet_at_its_last_hop_is_told(way: Router) -> None:
    """What traceroute relies on."""
    [said], out = way.from_vm(with_ttl(from_vm(FAR), 1))
    assert out == []
    assert (said[23], said[34], said[30:34]) == (1, 11, VM)
    assert way.from_lan(with_ttl(HOST_MAC + BOX_MAC + IP + udp(FAR, VM), 1)) == ([], [])


def test_what_must_not_leave_stays(way: Router) -> None:
    posing = GATEWAY_MAC + VM_MAC + IP + udp(PC, FAR)
    for frame in (posing, from_vm(b"\xe0\0\0\1"), from_vm(b"\xff" * 4), from_vm(VM), b"short",
                  VM_MAC + GATEWAY_MAC + IP + udp(VM, FAR), GATEWAY_MAC + VM_MAC + b"\x86\xdd" + bytes(60)):  # fmt: skip # noqa: E501
        assert way.from_vm(frame) == ([], [])


def test_a_computer_without_a_network_says_so(way: Router) -> None:
    way.set_lan(None)
    [said], out = way.from_vm(from_vm(FAR))
    assert (said[34], out) == (3, [])
    assert way.from_lan(HOST_MAC + BOX_MAC + IP + udp(FAR, VM)) == ([], [])


def test_a_silent_neighbour_fills_no_memory(way: Router, monkeypatch: pytest.MonkeyPatch) -> None:
    for number in range(2000):
        way.from_vm(from_vm(struct.pack("!I", 0xC0000200 + 2 + number % 200)))
        way.from_vm(from_vm(FAR))
    assert len(way._outside.waiting) <= router.MAX_ASKED
    assert all(len(f) <= router.MAX_WAITING for _, f in way._outside.waiting.values())
    later = time.monotonic() + 2
    monkeypatch.setattr(time, "monotonic", lambda: later)
    assert way.from_vm(from_vm(FAR))[1][0][12:14] == ARP, "asked again"


def test_the_gateway_keeps_its_address() -> None:
    one = router.gateway_mac("f3a1c4a0-3c50-4f0b-9d0e-7d1a4b1f0001")
    assert one == bytes.fromhex("024b531f0001")
