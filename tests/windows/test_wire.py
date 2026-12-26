"""The bridged network: frames between a card of the computer and the switch."""

from __future__ import annotations

import io
import queue
import struct
import threading
from collections.abc import Callable
from pathlib import Path

import pytest

from kvmstudio.backend import Conflict, Invalid, Unsupported
from kvmstudio.backend.windows import wire
from kvmstudio.backend.windows.networks import Network, Networks
from kvmstudio.backend.windows.store import Store
from kvmstudio.backend.windows.system import Adapter

OWN = bytes.fromhex("aabbccddeeff")
VM = bytes.fromhex("525400000001")
OTHER = bytes.fromhex("020000000002")


def _ip_frame(data: bytes, *, v6: bool = False, flags: int = 0x18) -> bytes:
    tcp = struct.pack("!HHIIBBHHH", 443, 5000, 1000, 7, 0x50, flags, 500, 0, 0)
    if v6:
        ip = struct.pack("!IHBB16s16s", 6 << 28, len(tcp + data), 6, 64, b"\1" * 16, b"\2" * 16)
        return VM + OTHER + b"\x86\xdd" + ip + tcp + data
    size = 20 + len(tcp + data)
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, size, 9, 0x4000, 64, 6, 0, b"\1" * 4, b"\2" * 4)
    return VM + OTHER + b"\x08\x00" + ip + tcp + data


def _adds_up(*parts: bytes) -> bool:
    data = b"".join(parts)
    return int.from_bytes(data + b"\0" * (len(data) % 2), "big") % 0xFFFF == 0


@pytest.mark.parametrize("v6", [False, True])
def test_joined_segments_are_cut_again(v6: bool) -> None:
    data = bytes(range(256)) * 20
    parts = wire.segments(_ip_frame(data, v6=v6))
    ip_end = 54 if v6 else 34
    assert all(len(p) <= wire.MAX_FRAME for p in parts)
    assert b"".join(p[ip_end + 20 :] for p in parts) == data
    at = 1000
    for part in parts:
        assert int.from_bytes(part[ip_end + 4 : ip_end + 8], "big") == at
        at += len(part) - ip_end - 20
        ends = part[22:54] if v6 else part[26:34]
        length = len(part) - ip_end
        assert _adds_up(ends, struct.pack("!II", 6, length), part[ip_end:])
        assert v6 or _adds_up(part[14:34])
    # Only the last one says that the data ends there.
    assert [p[ip_end + 13] for p in parts] == [0x10] * (len(parts) - 1) + [0x18]


def test_ordinary_frames_are_left_alone() -> None:
    frame = _ip_frame(b"x" * 1400)
    assert wire.segments(frame) == [frame]
    unknown = VM + OTHER + b"\x88\xb5" + bytes(3000)
    assert wire.segments(unknown) == [unknown]


class FakeCard:
    def __init__(self) -> None:
        self.sent: list[bytes] = []
        self.heard: list[set[bytes]] = []
        self.frames: queue.Queue[bytes | None] = queue.Queue()
        self.closed = False

    def read(self) -> bytes | None:
        frame = self.frames.get(timeout=5)
        if frame == b"out":
            raise OSError("the card was taken out")
        return frame

    def send(self, frames: list[bytes]) -> None:
        self.sent += frames

    def listen_for(self, addresses: set[bytes]) -> None:
        self.heard.append(set(addresses))

    def close(self) -> None:
        self.closed = True


def _stream(*frames: bytes, piece: int = 11) -> Callable[[int], bytes]:
    """A switch whose frames arrive in pieces of any size."""
    data = io.BytesIO(b"".join(struct.pack("!I", len(f)) + f for f in frames))
    return lambda room: data.read(min(room, piece))


def test_both_ways_and_a_card_that_comes_back(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wire, "RETRY_S", 0.01)
    cards = [FakeCard(), FakeCard()]
    opened = iter(cards)
    line = wire.Wire(lambda: next(opened), OWN)
    arrived: queue.Queue[bytes] = queue.Queue()

    def write(data: bytes) -> None:
        if data.endswith(b"stop"):
            raise OSError("the switch is gone")
        arrived.put(data)

    reader = threading.Thread(target=line.from_card, args=(write,))
    reader.start()
    cards[0].frames.put(None)
    cards[0].frames.put(b"hello")
    assert arrived.get(timeout=5) == b"\0\0\0\5hello"

    good = OTHER + VM + b"\x08\x00" + b"data"
    posing = OTHER + OWN + b"\x08\x00" + b"data"
    shared = OTHER + b"\xff" * 6 + b"\x08\x00"
    long = OTHER + VM + b"\x08\x00" + bytes(wire.LONGEST)
    line.from_switch(_stream(good, posing, long, shared, b"short", good))
    assert cards[0].sent == [good, good]
    assert cards[0].heard == [set(), {VM}]

    cards[0].frames.put(b"out")
    cards[1].frames.put(b"again")
    assert arrived.get(timeout=5) == b"\0\0\0\5again"
    assert cards[0].closed
    assert cards[1].heard == [{VM}]
    cards[1].frames.put(b"stop")
    reader.join(5)
    assert not reader.is_alive()
    assert cards[1].closed


def test_made_up_addresses_do_not_pile_up() -> None:
    line = wire.Wire(FakeCard, OWN)
    line.from_switch(_stream(*(OTHER + b"\2" + i.to_bytes(5, "big") + b"\0\0" for i in range(500))))
    assert len(line._cards) == wire.MAX_CARDS


def test_what_waits_leaves_together() -> None:
    card = FakeCard()
    calls: list[int] = []
    card.send = lambda frames: calls.append(len(frames))  # type: ignore[method-assign]
    line = wire.Wire(lambda: card, OWN)
    line._card = card
    frames = [OTHER + VM + bytes([i]) * 50 for i in range(20)]
    line.from_switch(_stream(*frames, piece=wire.CHUNK))
    assert calls == [20]


def test_a_length_no_switch_gives_ends_it() -> None:
    line = wire.Wire(FakeCard, OWN)
    line.from_switch(lambda _: b"\xff" * 100)
    assert not line._cards


WIRED = Adapter("{1}", "Ethernet", "Gigabit", OWN, False, True, True)
WIFI = Adapter("{2}", "Wi-Fi", "Wireless", OTHER, True, True, False)


@pytest.fixture
def networks(tmp_path: Path) -> Networks:
    store = Store(tmp_path / "machines")
    return Networks(
        tmp_path / "networks.json", tmp_path, "qemu", store, list, list, lambda: [WIFI, WIRED]
    )


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []
    monkeypatch.setattr(wire, "available", lambda: None)
    monkeypatch.setattr(wire, "check", lambda device, _own: seen.append(device))
    return seen


def test_a_network_joins_a_wired_card(networks: Networks, opened: list[str]) -> None:
    assert [c.name for c in networks.host_cards()] == ["Ethernet", "Wi-Fi"]
    networks.set_bridged("kvmnet0", "Ethernet")
    assert opened == [r"\Device\NPF_{1}"]
    [found] = networks.all()
    assert (found.kind, found.interface, found.bridge) == ("bridged", "Ethernet", None)
    with pytest.raises(Invalid):
        networks.set_bridged("kvmnet0", "Wi-Fi")
    with pytest.raises(Invalid):
        networks.set_bridged("kvmnet0", "gone")
    # What a NAT network has does not apply to it.
    networks.restore_defaults()
    assert len(networks.all()) == 3
    with pytest.raises(Conflict):
        networks.set_bridged("kvmnet8", "Ethernet")
    with pytest.raises(Conflict):
        networks.set_port_forwards("kvmnet0", [{}])


def test_a_card_taken_out(networks: Networks, opened: list[str]) -> None:
    network = Network("u", "kvmnet0", 0, "bridged", None, None, None, card="{gone}")
    with pytest.raises(Conflict) as gone:
        networks._uplink(network)
    assert gone.value.code == "net.no_card"
    assert opened == []


def test_without_npcap(networks: Networks, monkeypatch: pytest.MonkeyPatch) -> None:
    def missing() -> None:
        raise Unsupported("net.needs_npcap", "")

    monkeypatch.setattr(wire, "available", missing)
    with pytest.raises(Unsupported):
        networks.host_cards()
    assert networks.bridged_default().problem == "npcap"
    assert networks.add_bridged_default() == []


def test_the_default_bridge(networks: Networks, opened: list[str]) -> None:
    assert networks.restore_defaults() == ["kvmnet0", "kvmnet1", "kvmnet8"]
    assert opened == [r"\Device\NPF_{1}"]
    assert networks.bridged_default().card == "Ethernet"
    assert networks.restore_defaults() == ["kvmnet1", "kvmnet8"], "it keeps its card"
