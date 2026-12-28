"""Networks kept in a file, with a switch while VMs use them."""

from __future__ import annotations

import contextlib
import ipaddress
import json
import shutil
import socket
from collections.abc import Iterator
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import pytest

from kvmstudio.backend import Conflict, Invalid, NotFound, Unsupported
from kvmstudio.backend.types import DhcpRange, NetworkSpec, Reservation, default_dhcp
from kvmstudio.backend.windows import router, wire
from kvmstudio.backend.windows.networks import Networks
from kvmstudio.backend.windows.store import Card, Machine, SavedSnapshot, Store

from .test_switch import Cable, needs_ours

QEMU = shutil.which("qemu-system-x86_64")
needs_qemu = pytest.mark.skipif(QEMU is None, reason="QEMU is not installed")
SUBNET = ipaddress.IPv4Network("192.168.50.0/24")
A, B = Card("52:54:00:00:00:0a", "lab", "virtio"), Card("52:54:00:00:00:0b", "lab", "virtio")


class Lab:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.store = Store(folder / "vms")
        self.running: list[Machine] = []
        self.host = [("Ethernet", ipaddress.IPv4Network("192.168.101.0/24"))]
        self.nets = self.open()

    def open(self) -> Networks:
        return Networks(
            self.folder / "networks.json", self.folder, str(QEMU), self.store,
            lambda: self.running, lambda: self.host, list,
        )  # fmt: skip

    def vm(self, *cards: Card, name: str = "web") -> Machine:
        machine = Machine(str(uuid4()), name, 64, 1, "q35", nics=list(cards))
        self.store.add(machine)
        return machine

    def switches(self) -> list[Path]:
        return list(self.folder.glob("*.w"))


@pytest.fixture
def lab(tmp_path: Path) -> Iterator[Lab]:
    lab = Lab(tmp_path)
    yield lab
    lab.nets.close()
    lab.running = []
    lab.open().find_running()  # ends every switch left


def nat(subnet: ipaddress.IPv4Network = SUBNET) -> NetworkSpec:
    return NetworkSpec("nat", subnet, True, default_dhcp(subnet))


def rule(port: int, vm_ip: str = "192.168.50.128", **values: object) -> dict[str, object]:
    base = {"proto": "tcp", "host_address": "127.0.0.1", "host_port": port, "vm_ip": vm_ip,
            "vm_port": 22, "description": ""}  # fmt: skip
    return {**base, **values}


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def test_the_default_networks(lab: Lab) -> None:
    assert lab.nets.restore_defaults() == ["kvmnet1", "kvmnet8"]
    host_only, nat8 = lab.nets.all()
    assert (host_only.kind, host_only.subnet) == ("host_only", "192.168.102.0/24"), "101 is taken"
    assert (nat8.kind, nat8.subnet, nat8.host_ip) == ("nat", "192.168.108.0/24", "192.168.108.1")
    assert nat8.dhcp == DhcpRange("192.168.108.128", "192.168.108.254")
    assert nat8.managed
    assert nat8.active
    lab.nets.restore_defaults()
    assert len(lab.nets.all()) == 2


def test_the_address_of_this_computer_is_chosen(lab: Lab) -> None:
    lab.nets.create("lab", 2, nat())
    spec = NetworkSpec("nat", SUBNET, True, DhcpRange("192.168.50.128", "192.168.50.254"),
                       host_ip="192.168.50.254")  # fmt: skip
    lab.nets.update("lab", spec)
    [found] = lab.nets.all()
    assert found.host_ip == "192.168.50.254"
    assert found.dhcp == DhcpRange("192.168.50.128", "192.168.50.253")
    with pytest.raises(Invalid):
        lab.nets.update("lab", replace(spec, host_ip="10.0.0.1"))


def _no_npcap() -> None:
    raise Unsupported("net.needs_npcap", "Npcap is not installed")


def test_what_this_backend_cannot_do_is_said(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wire, "available", _no_npcap)
    with pytest.raises(Unsupported) as missing:
        lab.nets.create("lab", 2, NetworkSpec("routed", SUBNET, True, default_dhcp(SUBNET)))
    assert missing.value.code == "net.needs_npcap"
    tiny = ipaddress.IPv4Network("192.168.50.0/30")
    with pytest.raises(Invalid):
        lab.nets.create(
            "lab", 2, NetworkSpec("nat", tiny, True, DhcpRange("192.168.50.2", "192.168.50.2"))
        )
    assert lab.nets.all() == []


@needs_ours
@pytest.mark.parametrize("kind", ["nat", "routed"])
def test_a_small_subnet_has_room_or_is_refused(
    lab: Lab, monkeypatch: pytest.MonkeyPatch, kind: Literal["nat", "routed"]
) -> None:
    monkeypatch.setattr(wire, "available", lambda: None)
    small = ipaddress.IPv4Network("192.168.50.0/29")
    lab.nets.create("lab", 2, NetworkSpec(kind, small, True, None))
    [found] = lab.nets.all()
    assert found.dhcp is None
    lab.nets.plug(A)
    with pytest.raises(Invalid) as refused:
        lab.nets.create(
            "tiny", 3, NetworkSpec(kind, ipaddress.IPv4Network("192.168.60.0/30"), True, None)
        )
    assert refused.value.code == "net.too_small"


def test_names_numbers_and_subnets_are_unique(lab: Lab) -> None:
    lab.nets.create("lab", 2, nat())
    other = ipaddress.IPv4Network("192.168.60.0/24")
    for name, number, subnet in [
        ("lab", 3, other), ("two", 2, other), ("two", 3, SUBNET), ("two", 3, lab.host[0][1])
    ]:  # fmt: skip
        with pytest.raises(Conflict):
            lab.nets.create(name, number, nat(subnet))
    with pytest.raises(Invalid):
        lab.nets.create("../x", 3, nat(other))
    assert lab.nets.free_number() == 1


def test_a_network_in_use_stays(lab: Lab) -> None:
    lab.nets.create("lab", 2, nat())
    vm = lab.vm(A)
    with pytest.raises(Conflict):
        lab.nets.delete("lab")
    lab.nets.rename("lab", "office")
    assert lab.store.get(vm.uuid).nics[0].network == "office", "the VMs follow the new name"
    lab.running = [lab.store.get(vm.uuid)]
    with pytest.raises(Conflict):
        lab.nets.rename("office", "lab")
    with pytest.raises(Conflict):
        lab.nets.set_state("office", active=False, autostart=None)
    lab.running = []
    lab.store.remove(vm.uuid)
    lab.nets.delete("office")
    with pytest.raises(NotFound):
        lab.nets.delete("office")


def test_a_rename_reaches_the_snapshots(lab: Lab) -> None:
    lab.nets.create("lab", 2, nat())
    vm = lab.vm(A)
    with lab.store.edit(vm.uuid) as edited:
        kept = {"nics": [asdict(A), asdict(Card("52:54:00:00:00:0c", "other", "virtio"))]}
        edited.nics.clear()
        edited.snapshots.append(SavedSnapshot("one", "", 0, "shutoff", None, kept))
    lab.nets.rename("lab", "office")
    [snapshot] = lab.store.get(vm.uuid).snapshots
    assert [n["network"] for n in snapshot.machine["nics"]] == ["office", "other"]


def test_a_rename_that_fails_changes_nothing(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    lab.nets.create("lab", 2, nat())
    vms = [lab.vm(A), lab.vm(B, name="db")]

    def full(_networks: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(lab.nets, "_save", full)
    with pytest.raises(OSError, match="disk full"):
        lab.nets.rename("lab", "office")
    assert [n.name for n in lab.nets.all()] == ["lab"]
    assert {lab.store.get(vm.uuid).nics[0].network for vm in vms} == {"lab"}


def test_a_stopped_or_absent_network_takes_no_card(lab: Lab) -> None:
    with pytest.raises(NotFound):
        lab.nets.plug(A)
    lab.nets.create("lab", 2, nat())
    lab.nets.set_state("lab", active=False, autostart=None)
    with pytest.raises(Conflict):
        lab.nets.plug(A)


@pytest.mark.parametrize(
    "bad",
    [
        {"proto": "tcp 1\nquit"}, {"host_address": "127.0.0.1:1-10.0.0.1"}, {"host_port": 0},
        {"vm_ip": "192.168.60.1"}, {"vm_ip": "192.168.50.255"}, {"vm_port": True},
        {"host_port": 70000}, {"description": "x" * 201},
    ],
)  # fmt: skip
def test_a_bad_rule_is_refused(lab: Lab, bad: dict[str, Any]) -> None:
    lab.nets.create("lab", 2, nat())
    with pytest.raises(Invalid):
        lab.nets.set_port_forwards("lab", [rule(2222, **bad)])
    assert lab.nets.port_forwards() == {}


def test_a_taken_port_is_said_at_once(lab: Lab) -> None:
    lab.nets.create("lab", 2, nat())
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        with pytest.raises(Conflict):
            lab.nets.set_port_forwards("lab", [rule(other.getsockname()[1])])
    assert lab.nets.port_forwards() == {}


@needs_qemu
def test_the_switch_lives_as_long_as_its_cards(lab: Lab) -> None:
    lab.nets.create("lab", 2, nat())
    assert lab.switches() == []
    lab.nets.plug(A)
    lab.nets.plug(B)
    assert Cable(lab.folder, A.mac).dhcp_offer() == "192.168.50.128"
    lab.nets.unplug(A)
    assert len(lab.switches()) == 1
    Cable(lab.folder, B.mac)
    lab.nets.unplug(B)
    with pytest.raises((ConnectionRefusedError, FileNotFoundError)):
        Cable(lab.folder, B.mac)


@needs_qemu
def test_settings_change_while_a_vm_runs(lab: Lab) -> None:
    lab.nets.create("lab", 2, nat())
    lab.nets.plug(A)
    cable = Cable(lab.folder, A.mac)
    other = ipaddress.IPv4Network("192.168.60.0/24")
    assert not lab.nets.plan_update("lab", nat(other)).restart
    lab.nets.update("lab", nat(other))
    assert cable.dhcp_offer() == "192.168.60.128"


@needs_qemu
def test_rules_apply_to_a_running_network(lab: Lab) -> None:
    lab.nets.create("lab", 2, nat())
    first, second = free_port(), free_port()
    lab.nets.set_port_forwards("lab", [rule(first)])
    lab.nets.plug(A)
    socket.create_connection(("127.0.0.1", first), timeout=5).close()
    lab.nets.set_port_forwards("lab", [rule(second)])
    socket.create_connection(("127.0.0.1", second), timeout=5).close()
    with pytest.raises((ConnectionRefusedError, FileNotFoundError)):
        socket.create_connection(("127.0.0.1", first), timeout=5)
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        with pytest.raises(Conflict):
            lab.nets.set_port_forwards("lab", [rule(first), rule(taken.getsockname()[1])])
    assert [r["host_port"] for r in lab.nets.port_forwards()["lab"]] == [second]
    socket.create_connection(("127.0.0.1", second), timeout=5).close()


@needs_qemu
def test_networks_are_found_again(lab: Lab) -> None:
    lab.nets.create("lab", 2, nat())
    lab.nets.create("idle", 3, nat(ipaddress.IPv4Network("192.168.60.0/24")), autostart=False)
    lab.running = [lab.vm(A)]
    lab.nets.plug(A)
    lab.nets.close()
    lab.nets = lab.open()
    lab.nets.find_running()
    assert Cable(lab.folder, A.mac).dhcp_offer() == "192.168.50.128"
    assert {n.name: n.active for n in lab.nets.all()} == {"idle": False, "lab": True}
    lab.nets.unplug(A)
    assert json.loads((lab.folder / "networks.json").read_text())["version"] == 1


@needs_ours
def test_the_addresses_kept_for_a_card(lab: Lab) -> None:
    lab.nets.create("lab", 2, nat())
    lab.nets.set_reservations("lab", [Reservation(A.mac, "192.168.50.40", "web")])
    lab.nets.plug(A)
    lab.nets.plug(B)
    a, b = Cable(lab.folder, A.mac), Cable(lab.folder, B.mac)
    assert a.dhcp() == ("192.168.50.40", "192.168.50.1", "web")
    assert b.dhcp() == ("192.168.50.128", "192.168.50.1", None)
    # Changed while they run; the address of one is never given to the other.
    lab.nets.set_reservations("lab", [Reservation(A.mac, "192.168.50.128")])
    assert (a.dhcp_offer(), b.dhcp_offer()) == ("192.168.50.128", "192.168.50.129")
    assert lab.nets.reservations("lab") == [Reservation(A.mac, "192.168.50.128")]


@needs_ours
def test_the_gateway_that_is_announced(lab: Lab) -> None:
    alone = NetworkSpec("host_only", SUBNET, True, default_dhcp(SUBNET))
    lab.nets.create("lab", 2, alone)
    lab.nets.plug(A)
    cable = Cable(lab.folder, A.mac)
    assert cable.dhcp() == ("192.168.50.128", None, None)
    lab.nets.update("lab", replace(alone, gateway="custom", gateway_ip="192.168.50.254"))
    assert cable.dhcp() == ("192.168.50.128", "192.168.50.254", None)
    lab.nets.update("lab", NetworkSpec("nat", SUBNET, True, None))
    assert cable.dhcp() is None


@needs_ours
def test_the_range_ends_where_it_was_told(lab: Lab) -> None:
    lab.nets.create(
        "lab", 2, NetworkSpec("nat", SUBNET, True, DhcpRange("192.168.50.20", "192.168.50.20"))
    )
    lab.nets.plug(A)
    lab.nets.plug(B)
    assert Cable(lab.folder, A.mac).dhcp_offer() == "192.168.50.20"
    assert Cable(lab.folder, B.mac).dhcp_offer() is None


@pytest.mark.parametrize(
    "bad",
    [
        Reservation(A.mac, "192.168.50.1"),  # the gateway
        Reservation(A.mac, "192.168.50.2"),  # the DNS server
        Reservation(A.mac, "192.168.60.9"),
        Reservation("nonsense", "192.168.50.9"),
        Reservation(A.mac, "192.168.50.9", "a\nhost"),
    ],
)
def test_a_bad_reservation_is_refused(lab: Lab, bad: Reservation) -> None:
    lab.nets.create("lab", 2, nat())
    with pytest.raises(Invalid):
        lab.nets.set_reservations("lab", [bad])
    assert lab.nets.reservations("lab") == []


def test_reservations_go_with_their_subnet(lab: Lab) -> None:
    lab.nets.create("lab", 2, nat())
    lab.nets.set_reservations("lab", [Reservation(A.mac, "192.168.50.40")])
    lab.nets.update("lab", replace(nat(), vlans=True))
    assert len(lab.nets.reservations("lab")) == 1
    assert lab.nets.all()[0].vlans
    lab.nets.update("lab", nat(ipaddress.IPv4Network("192.168.60.0/24")))
    assert lab.nets.reservations("lab") == []


@needs_ours
def test_vlans_are_turned_on_while_a_vm_runs(lab: Lab) -> None:
    lab.nets.create("lab", 2, nat())
    tagged = Card(A.mac, "lab", "virtio", vlans=[10])
    lab.running = [lab.vm(tagged)]
    lab.nets.plug(tagged)
    cable = Cable(lab.folder, A.mac)
    assert cable.dhcp_offer() == "192.168.50.128", "a VLAN means nothing on this network yet"
    lab.nets.update("lab", replace(nat(), vlans=True))
    assert cable.dhcp_offer() is None
    tagged.vlans = []
    lab.nets.change_vlans(tagged)
    assert cable.dhcp_offer() == "192.168.50.128"


@needs_ours
def test_the_routed_network(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    """Its gateway is the router, which this computer has not joined to any card here."""
    monkeypatch.setattr(wire, "available", lambda: None)
    lab.nets.create("lab", 2, NetworkSpec("routed", SUBNET, True, default_dhcp(SUBNET)))
    [found] = lab.nets.all()
    assert (found.kind, found.forward_mode) == ("routed", "route")
    lab.nets.plug(A)
    cable = Cable(lab.folder, A.mac)
    assert cable.dhcp() == ("192.168.50.128", "192.168.50.1", None)
    ask = router.arp(1, cable.mac, bytes([192, 168, 50, 128]), bytes(6),
                     bytes([192, 168, 50, 1]), router.BROADCAST)  # fmt: skip
    cable.sock.settimeout(1)
    said = b""
    for _ in range(20):  # its process takes a moment to be there
        cable.send(ask)
        with contextlib.suppress(TimeoutError):
            said = cable.receive()
        if said[12:14] == router.ARP and said[20:22] == b"\0\2":
            break
    log = next(lab.folder.glob("*.router.log")).read_text()
    assert said[22:28] == router.gateway_mac(found.uuid), log
