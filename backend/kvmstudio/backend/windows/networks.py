"""Virtual networks on Windows: their settings in one file, a switch for each
network that a running VM uses (see switch.py).

A switch starts with the first card plugged into it and ends with the last
one: a network without a running VM costs nothing.

QEMU's user mode network gives the addresses, the names and the NAT. It reads the
settings of its DHCP server in a file, at each request: the range, the gateway it
announces and the reservations change without a restart. The host has no address of
its own on these networks.
"""

from __future__ import annotations

import contextlib
import ipaddress
import itertools
import json
import logging
import socket
import threading
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from ..common.network_rules import (
    NAME_RE,
    RESERVED_NUMBERS,
    bridged_default,
    check_card,
    check_reservations,
    check_spec,
    fit_range,
)
from ..errors import BackendError, Conflict, Invalid, NotFound, Unsupported
from ..types import (
    BRIDGE_PREFIX,
    DEFAULT_SUBNET_STARTS,
    DEFAULTS,
    MAX_NUMBER,
    DefaultNetwork,
    DhcpRange,
    EditableKind,
    GatewayMode,
    HostCard,
    NetworkInfo,
    NetworkSpec,
    Reservation,
    UpdatePlan,
    default_dhcp,
    default_gateway,
)
from . import router, wire
from .qmp import QmpBusy
from .store import Card, Machine, Store, write_json
from .switch import Forward, Joined, Switch, Uplink
from .system import Adapter

log = logging.getLogger(__name__)

# What the table of slirp holds (slirp-dhcp.patch).
DHCP_LEASES = 256
MAX_FORWARDS = 256
# The host, the DNS server, slirp itself and a VM.
SMALLEST = 29
MAX_DESCRIPTION = 200

HostSubnets = Callable[[], Iterable[tuple[str, ipaddress.IPv4Network]]]


@dataclass(slots=True)
class Network:
    uuid: str
    name: str
    number: int
    kind: EditableKind | Literal["bridged"]
    subnet: str | None
    host_ip: str | None
    dhcp: tuple[str, str] | None
    autostart: bool = True
    active: bool = True
    forwards: list[dict[str, Any]] = field(default_factory=list)
    # Bridged only: the card of the computer it joins (Adapter.id).
    card: str | None = None
    vlans: bool = False
    gateway: GatewayMode | None = None
    gateway_ip: str | None = None
    reservations: list[dict[str, str]] = field(default_factory=list)

    @property
    def bridge(self) -> str:
        return f"{BRIDGE_PREFIX}{self.number}"

    def own_addresses(self) -> list[ipaddress.IPv4Address]:
        """Those of the DNS server and, on a routed network, of slirp itself."""
        if self.subnet is None or self.host_ip is None:
            return []
        host = ipaddress.IPv4Address(self.host_ip)
        start, end = (ipaddress.IPv4Address(a) for a in self.dhcp or (host, host))
        free = (
            a
            for a in ipaddress.IPv4Network(self.subnet).hosts()
            if a != host and not start <= a <= end
        )
        return list(itertools.islice(free, 2 if self.kind == "routed" else 1))

    def uplink(self) -> Uplink | None:
        """What QEMU needs to serve addresses; None for a bare switch."""
        if self.subnet is None or self.host_ip is None:
            return None
        subnet = ipaddress.IPv4Network(self.subnet)
        host = ipaddress.IPv4Address(self.host_ip)
        own = self.own_addresses()
        # Without a server slirp still wants a first address: any other than its own.
        first = next(a for a in reversed([*itertools.islice(subnet.hosts(), 4)])
                     if a not in (host, *own))  # fmt: skip
        start = ipaddress.IPv4Address(self.dhcp[0]) if self.dhcp else first
        if self.kind == "routed":
            gateway = ipaddress.IPv4Interface(f"{host}/{subnet.prefixlen}")
            mac = router.gateway_mac(self.uuid)
            return Uplink(subnet, own[1], own[0], start, False, gateway, mac)
        return Uplink(subnet, host, own[0], start, isolated=self.kind == "host_only")

    def dhcp_settings(self) -> str:
        """What slirp reads (see slirp-dhcp.patch)."""
        if self.dhcp is None:
            return "off\n"
        mode = self.gateway or default_gateway(self.kind)
        gateway = {"host": self.host_ip, "custom": self.gateway_ip}.get(mode) or "none"
        lines = [f"end {self.dhcp[1]}", f"gateway {gateway}"]
        lines += [f"host {r['mac']} {r['ip']} {r['name']}".rstrip() for r in self.reservations]
        return "".join(f"{line}\n" for line in lines)


def fitted(spec: NetworkSpec) -> NetworkSpec:
    """The settings as this backend can keep them, checked."""
    if spec.kind == "routed":
        wire.available()
    vlans = spec.vlans
    # On a host-only network, an address without a DHCP server would be nobody's.
    served = spec.dhcp is not None or spec.kind != "host_only"
    spec = fit_range(
        NetworkSpec(
            spec.kind,
            spec.subnet if served else None,
            served,
            spec.dhcp,
            spec.host_ip if served else None,
            spec.gateway if served else None,
            spec.gateway_ip if served else None,
        )
    )
    check_spec(spec)
    spec = replace(spec, vlans=vlans)
    if spec.subnet is not None and spec.subnet.prefixlen > SMALLEST:
        raise Invalid("net.too_small", f"{spec.subnet} has no room for the DNS address")
    if spec.dhcp is None or spec.subnet is None:
        return spec
    start = ipaddress.IPv4Address(spec.dhcp.start)
    end = min(ipaddress.IPv4Address(spec.dhcp.end), start + (DHCP_LEASES - 1))
    host, needed = spec.host_address(), 2 if spec.kind == "routed" else 1
    free = (a for a in spec.subnet.hosts() if a != host and not start <= a <= end)
    if len(list(itertools.islice(free, needed))) < needed:
        raise Invalid("net.bad_dhcp", "Leave an address outside the DHCP range, for DNS")
    return replace(spec, dhcp=DhcpRange(str(start), str(end)), host_ip=str(host))


class Networks:
    def __init__(
        self,
        file: Path,
        run: Path,
        program: str,
        store: Store,
        running: Callable[[], list[Machine]],
        host_subnets: HostSubnets,
        adapters: Callable[[], list[Adapter]],
    ) -> None:
        self._file = file
        self._run = run
        self._program = program
        self._store = store
        self._running = running
        self._host_subnets = host_subnets
        self._adapters = adapters
        self._lock = threading.RLock()
        self._switches: dict[str, Switch] = {}
        # The cards of the running VMs: address -> network.
        self._plugged: dict[str, str] = {}

    # Settings

    def _load(self) -> list[Network]:
        try:
            data = json.loads(self._file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        return [
            Network(**{**n, "dhcp": tuple(n["dhcp"]) if n["dhcp"] else None})
            for n in data["networks"]
        ]

    def _save(self, networks: list[Network]) -> None:
        write_json(self._file, {"version": 1, "networks": [asdict(n) for n in networks]})

    @contextlib.contextmanager
    def _edit(self, name: str) -> Any:
        with self._lock:
            networks = self._load()
            network = _named(networks, name)
            yield network
            self._save(networks)

    def _users(self) -> dict[str, set[str]]:
        """Network -> names of the VMs using it, now or at their next start."""
        users: dict[str, set[str]] = {}
        for machine in [*self._store.all(), *self._running()]:
            for card in machine.nics:
                users.setdefault(card.network, set()).add(machine.name)
        return users

    def _running_users(self, name: str) -> list[str]:
        return sorted(m.name for m in self._running() if any(c.network == name for c in m.nics))

    def all(self) -> list[NetworkInfo]:
        with self._lock:
            networks, users = self._load(), self._users()
        bridged = any(n.kind == "bridged" for n in networks)
        cards = {a.id: a.name for a in self._adapters()} if bridged else {}
        return sorted(
            (
                replace(
                    _info(n, tuple(sorted(users.get(n.name, ())))),
                    # A card taken out has no name any more.
                    interface=cards.get(n.card, n.card) if n.card else None,
                )
                for n in networks
            ),
            key=lambda n: n.name.casefold(),
        )

    def bridges(self) -> dict[str, str]:
        return {n.name: n.bridge for n in self._load() if n.kind != "bridged"}

    def check_known(self, name: str) -> None:
        """Raise when a card cannot be plugged there: no such network."""
        _named(self._load(), name)

    def free_number(self) -> int:
        used = {n.number for n in self._load()} | RESERVED_NUMBERS
        for number in range(1, MAX_NUMBER + 1):
            if number not in used:
                return number
        raise Conflict("net.no_free_number", "Every kvmnet number is taken")

    def free_subnet(self, start: int) -> ipaddress.IPv4Network:
        taken = [ipaddress.IPv4Network(n.subnet) for n in self._load() if n.subnet]
        taken += [subnet for _name, subnet in self._host_subnets()]
        for third in [*range(start, 255), *range(1, start)]:
            candidate = ipaddress.IPv4Network(f"192.168.{third}.0/24")
            if not any(candidate.overlaps(t) for t in taken):
                return candidate
        raise Conflict("net.no_free_subnet", "No free 192.168.x.0/24 subnet")

    def _check_overlap(self, spec: NetworkSpec, ignore: str | None = None) -> None:
        if spec.subnet is None:
            return
        for net in self._load():
            if net.name != ignore and net.subnet:
                other = ipaddress.IPv4Network(net.subnet)
                if spec.subnet.overlaps(other):
                    raise Conflict("net.overlap", f"{spec.subnet} overlaps {net.name} ({other})")
        for name, other in self._host_subnets():
            if spec.subnet.overlaps(other):
                raise Conflict("net.overlap", f"{spec.subnet} overlaps {name} ({other})")

    def create(self, name: str, number: int, spec: NetworkSpec, *, autostart: bool = True) -> str:
        if not NAME_RE.match(name):
            raise Invalid("net.bad_name", f"invalid network name: {name}")
        if number in RESERVED_NUMBERS or not 0 < number <= MAX_NUMBER:
            raise Invalid("net.bad_number", f"kvmnet{number} cannot be used")
        spec = fitted(spec)
        with self._lock:
            networks = self._load()
            if any(n.name == name for n in networks):
                raise Conflict("net.exists", f"{name} already exists")
            if any(n.number == number for n in networks):
                raise Conflict("net.bridge_taken", f"{BRIDGE_PREFIX}{number} is already used")
            self._check_overlap(spec)
            network = Network(str(uuid4()), name, number, spec.kind, None, None, None, autostart)
            _apply(network, spec)
            self._save([*networks, network])
        return name

    def plan_update(self, name: str, spec: NetworkSpec) -> UpdatePlan:
        _editable(_named(self._load(), name))
        self._check_overlap(fitted(spec), name)
        # The switch takes new settings while the cards stay plugged.
        return UpdatePlan(restart=False, running=())

    def update(
        self,
        name: str,
        spec: NetworkSpec,
        *,
        stop_vms: Literal["shutdown", "poweroff"] | None = None,
    ) -> None:
        del stop_vms  # never needed here
        spec = fitted(spec)
        with self._edit(name) as network:
            _editable(network)
            self._check_overlap(spec, name)
            before, tagged = network.uplink(), network.vlans
            _apply(network, spec)
            if network.reservations:
                try:
                    _check_reserved(network, network.reservations)
                except Invalid:
                    # They are of the former subnet, or of a server that is gone.
                    network.reservations = []
            # A rule leads to an address of the former subnet: it leads nowhere now.
            if spec.kind != "nat" or spec.subnet is None:
                network.forwards = []
            else:
                network.forwards = [
                    f for f in network.forwards if ipaddress.IPv4Address(f["vm_ip"]) in spec.subnet
                ]
            switch = self._switches.get(name)
            if switch is None:
                return
            self._write_dhcp(network)
            if (network.uplink(), network.vlans) != (before, tagged):
                switch.set_uplink(network.uplink(), filtered=network.vlans)
                self._open_ports(switch, network)
            if network.vlans != tagged:
                for card in self._running_cards(name):
                    switch.set_vlans(card.mac, _tags(network, card))

    def host_cards(self) -> list[HostCard]:
        wire.available()
        cards = [
            HostCard(a.name, a.description, a.wireless, a.connected, a.default)
            for a in self._adapters()
        ]
        return sorted(cards, key=lambda c: (not c.default, c.wireless, c.name.casefold()))

    def set_bridged(self, name: str, card: str) -> None:
        if not NAME_RE.match(name):
            raise Invalid("net.bad_name", f"invalid network name: {name}")
        check_card(card, self.host_cards())
        adapter = next(a for a in self._adapters() if a.name == card)
        wire.check(wire.device_name(adapter.id), adapter.mac)
        with self._lock:
            networks = self._load()
            network = next((n for n in networks if n.name == name), None)
            if network is None:
                network = Network(str(uuid4()), name, 0, "bridged", None, None, None)
                networks.append(network)
            elif network.kind != "bridged":
                raise Conflict("net.exists", f"{name} already exists")
            elif running := self._running_users(name):
                raise Conflict("net.in_use", "Running VMs use it: " + ", ".join(running))
            network.card = adapter.id
            self._save(networks)

    def _uplink(self, network: Network) -> Uplink | Joined | None:
        if network.kind != "bridged":
            return network.uplink()
        adapter = next((a for a in self._adapters() if a.id == network.card), None)
        if adapter is None:
            raise Conflict("net.no_card", f"{network.name}: the network card is not there")
        wire.check(wire.device_name(adapter.id), adapter.mac)
        return Joined(wire.device_name(adapter.id), adapter.mac)

    def rename(self, name: str, new_name: str) -> None:
        if not NAME_RE.match(new_name):
            raise Invalid("net.bad_name", f"invalid network name: {new_name}")
        with self._lock:
            networks = self._load()
            network = _named(networks, name)
            if any(n.name == new_name for n in networks):
                raise Conflict("net.exists", f"{new_name} already exists")
            if running := self._running_users(name):
                raise Conflict("net.in_use", "Running VMs use it: " + ", ".join(running))
            network.name = new_name
            changed: list[str] = []
            try:
                for machine in self._store.all():
                    if _follow(machine, name, new_name):
                        with self._store.edit(machine.uuid) as edited:
                            _follow(edited, name, new_name)
                        changed.append(machine.uuid)
                self._save(networks)
            except Exception:
                # The network and everything that names it, or nothing.
                for uuid in changed:
                    with self._store.edit(uuid) as edited:
                        _follow(edited, new_name, name)
                raise

    def set_state(self, name: str, *, active: bool | None, autostart: bool | None) -> None:
        with self._edit(name) as network:
            if autostart is not None:
                network.autostart = autostart
            if active is False and (running := self._running_users(name)):
                raise Conflict("net.in_use", "Running VMs use it: " + ", ".join(running))
            if active is not None:
                network.active = active

    def delete(self, name: str) -> None:
        with self._lock:
            networks = self._load()
            network = _named(networks, name)
            if users := sorted(self._users().get(name, ())):
                raise Conflict("net.in_use", "Used by: " + ", ".join(users))
            networks.remove(network)
            self._save(networks)

    def reservations(self, name: str) -> list[Reservation]:
        found = [Reservation(**r) for r in _named(self._load(), name).reservations]
        return sorted(found, key=lambda r: ipaddress.IPv4Address(r.ip))

    def set_reservations(self, name: str, wanted: list[Reservation]) -> None:
        with self._edit(name) as network:
            _editable(network)
            rows = [{**asdict(r), "mac": r.mac.lower()} for r in wanted]
            _check_reserved(network, rows)
            network.reservations = rows
            if name in self._switches:
                self._write_dhcp(network)

    def _dhcp_file(self, network: Network) -> Path:
        return self._control(network).with_suffix(".dhcp")

    def _write_dhcp(self, network: Network) -> None:
        """Whole or not at all: slirp may read it at this moment."""
        path = self._dhcp_file(network)
        partial = path.with_suffix(".tmp")
        partial.write_text(network.dhcp_settings(), encoding="ascii", newline="\n")
        partial.replace(path)

    def has_vlans(self, name: str) -> bool:
        return _named(self._load(), name).vlans

    def _running_cards(self, name: str) -> list[Card]:
        return [c for m in self._running() for c in m.nics if c.network == name]

    def change_vlans(self, card: Card) -> None:
        """Those of a card of a running VM, which stays plugged."""
        with self._lock:
            switch = self._switches.get(card.network)
            if switch is not None:
                switch.set_vlans(card.mac, _tags(_named(self._load(), card.network), card))

    def create_default(self, name: str) -> None:
        kind, number = DEFAULTS[name]
        subnet = self.free_subnet(DEFAULT_SUBNET_STARTS[name])
        self.create(name, number, NetworkSpec(kind, subnet, True, default_dhcp(subnet)))

    def bridged_default(self) -> DefaultNetwork:
        try:
            cards: list[HostCard] | None = self.host_cards()
        except Unsupported:
            cards = None  # Npcap is not there: nothing can join a card
        return bridged_default(self.all(), cards)

    def add_bridged_default(self) -> list[str]:
        """The bridged network where there is none and a wired card to join."""
        wanted = self.bridged_default()
        if wanted.exists or wanted.card is None:
            return []
        self.set_bridged(wanted.name, wanted.card)
        return [wanted.name]

    def leases(self, name: str) -> dict[str, str] | None:
        del name  # QEMU keeps no list of them
        return None

    def restore_defaults(self) -> list[str]:
        for name, (kind, _number) in DEFAULTS.items():
            existing = next((n for n in self._load() if n.name == name), None)
            if existing is None:
                self.create_default(name)
                continue
            subnet = (
                ipaddress.IPv4Network(existing.subnet)
                if existing.subnet
                else self.free_subnet(DEFAULT_SUBNET_STARTS[name])
            )
            self.update(name, NetworkSpec(kind, subnet, True, default_dhcp(subnet)))
        return [*self.add_bridged_default(), *DEFAULTS]

    # Port forwarding

    def port_forwards(self) -> dict[str, list[dict[str, Any]]]:
        return {n.name: n.forwards for n in self._load() if n.forwards}

    def set_port_forwards(self, name: str, rules: list[dict[str, Any]]) -> None:
        with self._edit(name) as network:
            if not rules and not network.forwards:
                return
            if network.kind != "nat" or network.subnet is None:
                raise Conflict("net.not_nat", f"{name} is not a NAT network")
            subnet = ipaddress.IPv4Network(network.subnet)
            if len(rules) > MAX_FORWARDS:
                raise Invalid("net.bad_forward", f"at most {MAX_FORWARDS} rules")
            wanted = [_forward(r, subnet) for r in rules]
            if len({w.listener() for w in wanted}) != len(wanted):
                raise Invalid("net.bad_forward", "Two rules use the same port of the host")
            former = [_forward(r, subnet) for r in network.forwards]
            added = [w for w in wanted if w not in former]
            removed = [f for f in former if f not in wanted]
            switch = self._switches.get(name)
            if switch is None:
                for rule in added:
                    _check_free(rule, {f.listener() for f in former})
            else:
                self._change_ports(switch, added, removed)
            network.forwards = rules

    def _change_ports(self, switch: Switch, added: list[Forward], removed: list[Forward]) -> None:
        for rule in removed:
            switch.unforward(rule)
        opened: list[Forward] = []
        try:
            for rule in added:
                switch.forward(rule)
                opened.append(rule)
        except BackendError:
            # All the rules or none: back to what the file still says.
            for rule in opened:
                switch.unforward(rule)
            for rule in removed:
                with contextlib.suppress(BackendError):
                    switch.forward(rule)
            raise

    def _open_ports(self, switch: Switch, network: Network) -> None:
        if network.subnet is None:
            return
        for raw in network.forwards:
            try:
                switch.forward(_forward(raw, ipaddress.IPv4Network(network.subnet)))
            except BackendError as exc:
                # A port taken by another program must not keep the VM off.
                log.warning("%s: port not forwarded: %s", network.name, exc.detail)

    # Cards of the running VMs

    def plug(self, card: Card) -> None:
        with self._lock:
            network = _named(self._load(), card.network)
            if not network.active:
                raise Conflict("libvirt.invalid_state", f"network {network.name} is not active")
            self._switch(network).plug(card.mac, _tags(network, card))
            self._plugged[card.mac] = network.name

    def unplug(self, card: Card) -> None:
        with self._lock:
            name = self._plugged.pop(card.mac, None)
            switch = self._switches.get(name) if name is not None else None
            if name is None or switch is None:
                return
            if name in self._plugged.values():
                switch.unplug(card.mac)
            else:
                del self._switches[name]
                switch.stop()

    def _control(self, network: Network) -> Path:
        return self._run / f"{network.uuid.replace('-', '')}.w"

    def _switch(self, network: Network) -> Switch:
        switch = self._switches.get(network.name)
        if switch is not None and not switch.closed:
            return switch
        control = self._control(network)
        try:
            left = Switch.find(control)
        except QmpBusy as exc:
            raise Conflict(
                "libvirt.invalid_state", f"{network.name} is used by another KVM Studio"
            ) from exc
        if left is not None:
            left.stop()
        uplink = self._uplink(network)
        self._write_dhcp(network)
        switch = Switch.start(
            self._program,
            control,
            control.with_suffix(".log"),
            uplink,
            filtered=network.vlans,
            dhcp=self._dhcp_file(network),
        )
        self._switches[network.name] = switch
        self._open_ports(switch, network)
        # A switch that crashed: the VMs come back to the new one by themselves.
        cards = {c.mac: c for c in self._running_cards(network.name)}
        for mac, name in self._plugged.items():
            if name == network.name:
                switch.plug(mac, _tags(network, cards.get(mac)))
        return switch

    def find_running(self) -> None:
        """Take back the switches of the VMs left running, and end the others."""
        cards = {c.mac: c.network for m in self._running() for c in m.nics}
        with self._lock:
            networks = self._load()
            for network in networks:
                try:
                    switch = Switch.find(self._control(network))
                except QmpBusy:
                    continue
                used = network.name in cards.values()
                if switch is not None and used:
                    self._switches[network.name] = switch
                elif switch is not None:
                    switch.stop()
                if not used and not network.autostart:
                    network.active = False
            self._plugged = cards
            if networks:
                self._save(networks)

    def close(self) -> None:
        with self._lock:
            for switch in self._switches.values():
                switch.release()
            self._switches.clear()


def _named(networks: list[Network], name: str) -> Network:
    for network in networks:
        if network.name == name:
            return network
    raise NotFound("libvirt.no_network", f"network {name} not found")


def _follow(machine: Machine, name: str, new_name: str) -> bool:
    """The new name of a network, in a VM and in its snapshots; whether it was used there."""
    used = False
    for card in machine.nics:
        if card.network == name:
            card.network, used = new_name, True
    for snapshot in [*machine.snapshots, *([machine.suspended] if machine.suspended else [])]:
        for kept in snapshot.machine.get("nics", []):
            if kept["network"] == name:
                kept["network"], used = new_name, True
    return used


def _editable(network: Network) -> None:
    if network.kind == "bridged":
        raise Conflict("net.not_editable", f"{network.name} is not a host-only or NAT network")


def _tags(network: Network, card: Card | None) -> tuple[int, ...] | None:
    """The VLANs of a card on this network; None when it has none at all."""
    return tuple(card.vlans if card is not None else ()) if network.vlans else None


def _check_reserved(network: Network, rows: list[dict[str, str]]) -> None:
    if network.dhcp is None:
        raise Invalid("net.no_dhcp", "This network has no DHCP server")
    check_reservations([Reservation(**r) for r in rows], network.subnet, network.host_ip)
    own = {str(a) for a in network.own_addresses()}
    for row in rows:
        if row["ip"] in own:
            raise Invalid("net.bad_reservation", f"{row['ip']} is the one of the DNS server")


def _apply(network: Network, spec: NetworkSpec) -> None:
    network.kind = spec.kind
    network.subnet = str(spec.subnet) if spec.subnet else None
    network.host_ip = spec.host_ip
    network.dhcp = (spec.dhcp.start, spec.dhcp.end) if spec.dhcp else None
    network.vlans = spec.vlans
    network.gateway, network.gateway_ip = spec.gateway, spec.gateway_ip


def _info(network: Network, users: tuple[str, ...]) -> NetworkInfo:
    return NetworkInfo(
        name=network.name,
        uuid=network.uuid,
        kind=network.kind,
        forward_mode={"nat": "nat", "routed": "route", "bridged": "bridge"}.get(network.kind),
        bridge=network.bridge if network.kind != "bridged" else None,
        active=network.active,
        autostart=network.autostart,
        persistent=True,
        subnet=network.subnet,
        host_ip=network.host_ip,
        dhcp=DhcpRange(*network.dhcp) if network.dhcp else None,
        used_by=users,
        gateway=network.gateway or default_gateway(network.kind),
        gateway_ip=network.gateway_ip,
        vlans=network.vlans,
    )


def _forward(raw: dict[str, Any], subnet: ipaddress.IPv4Network) -> Forward:
    """A rule, checked: it becomes part of a command line of QEMU's monitor."""

    def bad(detail: str) -> Invalid:
        return Invalid("net.bad_forward", detail)

    if raw.get("proto") not in ("tcp", "udp"):
        raise bad("the protocol is tcp or udp")
    ports = []
    for key in ("host_port", "vm_port"):
        port = raw.get(key)
        if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
            raise bad(f"{key} is a port between 1 and 65535")
        ports.append(port)
    try:
        host = ipaddress.IPv4Address(raw["host_address"])
        vm = ipaddress.IPv4Address(raw["vm_ip"])
    except (KeyError, ValueError) as exc:
        raise bad(str(exc)) from exc
    if vm not in subnet or vm in (subnet.network_address, subnet.broadcast_address):
        raise bad(f"{vm} is not an address of {subnet}")
    if len(str(raw.get("description", ""))) > MAX_DESCRIPTION:
        raise bad("the description is too long")
    return Forward(raw["proto"], str(host), ports[0], str(vm), ports[1])


def _check_free(rule: Forward, ours: set[str]) -> None:
    """Say now that a port is taken, rather than at the next start of a VM."""
    if rule.listener() in ours:
        return
    kind = socket.SOCK_STREAM if rule.proto == "tcp" else socket.SOCK_DGRAM
    with socket.socket(socket.AF_INET, kind) as probe:
        try:
            probe.bind((rule.host_address, rule.host_port))
        except OSError as exc:
            raise Conflict("net.forward_failed", f"{rule.listener()}: {exc.strerror}") from exc
