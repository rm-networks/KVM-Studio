"""What a virtual network may be: the same rules whatever creates it."""

from __future__ import annotations

import ipaddress
import re

from ..errors import Invalid
from ..types import (
    BRIDGED_NAME,
    MAX_VLAN,
    MAX_VLANS,
    BridgeProblem,
    DefaultNetwork,
    DhcpRange,
    HostCard,
    NetworkInfo,
    NetworkSpec,
    Reservation,
    default_gateway,
)

RESERVED_NUMBERS = {0}  # kvmnet0 is the bridged network, which has no bridge of its own
MAC_RE = re.compile(r"^[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5}$")
HOST_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,49}$")


def check_card(name: str, cards: list[HostCard]) -> None:
    """A bridged network joins a wired card of this computer."""
    card = next((c for c in cards if c.name == name), None)
    if card is None:
        raise Invalid("net.no_card", f"no network card {name}")
    if card.wireless:
        raise Invalid("net.wireless_card", f"{name} is a Wi-Fi card")


def bridged_default(networks: list[NetworkInfo], cards: list[HostCard] | None) -> DefaultNetwork:
    """The bridged network of the first start, on the wired card in use.

    cards: None when this computer cannot be asked (no Npcap on Windows).
    """
    found = next((n for n in networks if n.kind == "bridged" or n.name == BRIDGED_NAME), None)
    if found is not None:
        return DefaultNetwork(found.name, "bridged", None, True, found.interface)
    wired = [c for c in cards or [] if not c.wireless]
    if wired:
        card = min(wired, key=lambda c: (not c.connected, not c.default)).name
        return DefaultNetwork(BRIDGED_NAME, "bridged", None, False, card)
    # An access point only takes the address of its own station: the cards of the
    # VMs would get no answer. They have the NAT network there.
    problem: BridgeProblem = "npcap" if cards is None else "wifi" if cards else "no_card"
    return DefaultNetwork(BRIDGED_NAME, "bridged", None, False, problem=problem)


def check_reservations(wanted: list[Reservation], subnet: str | None, host: str | None) -> None:
    """Every address in the network, each card and each address once."""
    if subnet is None or host is None:
        raise Invalid("net.no_dhcp", "This network has no DHCP server")
    network = ipaddress.IPv4Network(subnet)
    taken = {ipaddress.IPv4Address(host), network.network_address, network.broadcast_address}
    cards: set[str] = set()
    for item in wanted:
        if not MAC_RE.match(item.mac) or int(item.mac[1], 16) & 1:
            raise Invalid("net.bad_mac", f"invalid MAC address: {item.mac}")
        if item.name and not HOST_RE.match(item.name):
            raise Invalid("net.bad_host_name", f"invalid host name: {item.name}")
        try:
            address = ipaddress.IPv4Address(item.ip)
        except ValueError as exc:
            raise Invalid("net.bad_reservation", str(exc)) from exc
        if address not in network or address in taken:
            raise Invalid("net.bad_reservation", f"{address} cannot be reserved in {network}")
        if item.mac.lower() in cards:
            raise Invalid("net.bad_reservation", f"{item.mac} is there twice")
        taken.add(address)
        cards.add(item.mac.lower())


def fit_range(spec: NetworkSpec) -> NetworkSpec:
    """Move the DHCP range off the host address when it falls inside it."""
    if spec.dhcp is None or spec.subnet is None or not spec.host_adapter:
        return spec
    try:
        start = ipaddress.IPv4Address(spec.dhcp.start)
        end = ipaddress.IPv4Address(spec.dhcp.end)
        host = spec.host_address()
    except ValueError:
        return spec
    if host is None or not start <= host <= end:
        return spec
    # Keep the larger side of the range.
    below, above = int(host) - int(start), int(end) - int(host)
    if below == 0 and above == 0:
        return spec
    if above >= below:
        dhcp = DhcpRange(str(host + 1), str(end))
    else:
        dhcp = DhcpRange(str(start), str(host - 1))
    return NetworkSpec(
        spec.kind, spec.subnet, spec.host_adapter, dhcp,
        spec.host_ip, spec.gateway, spec.gateway_ip,
    )  # fmt: skip


def check_vlans(vlans: tuple[int, ...]) -> tuple[int, ...]:
    """The VLANs of a card, in order and once each."""
    if len(vlans) > MAX_VLANS or any(not 1 <= v <= MAX_VLAN for v in vlans):
        raise Invalid("net.bad_vlan", f"at most {MAX_VLANS} VLANs, from 1 to {MAX_VLAN}")
    return tuple(sorted(set(vlans)))


def check_spec(spec: NetworkSpec) -> None:
    def bad(code: str, detail: str) -> Invalid:
        return Invalid(f"net.{code}", detail)

    def usable(value: str, what: str) -> ipaddress.IPv4Address:
        try:
            address = ipaddress.IPv4Address(value)
        except ValueError as exc:
            raise bad("bad_address", f"{what}: {exc}") from exc
        assert spec.subnet is not None  # noqa: S101 (checked by the callers)
        if address not in spec.subnet:
            raise bad("address_outside", f"{what} {address} is not in {spec.subnet}")
        if address in (spec.subnet.network_address, spec.subnet.broadcast_address):
            raise bad("address_reserved", f"{what} {address} is the network or broadcast address")
        return address

    if spec.kind != "host_only" and not spec.host_adapter:
        raise bad("nat_needs_adapter", "A NAT or routed network always has a host address")
    if spec.host_adapter or spec.dhcp is not None:
        if spec.subnet is None:
            raise bad("subnet_required", "A subnet is required")
        if not (8 <= spec.subnet.prefixlen <= 30):
            raise bad("bad_prefix", "Use a prefix between /8 and /30")
        if not spec.subnet.is_private:
            raise bad("not_private", "Use a private address range")
    host = None
    if spec.host_adapter and spec.subnet is not None and spec.host_ip:
        host = usable(spec.host_ip, "Host address")
    elif spec.host_adapter and spec.subnet is not None:
        host = next(spec.subnet.hosts())
    if spec.dhcp is not None:
        if not spec.host_adapter:
            raise bad("dhcp_needs_adapter", "libvirt's DHCP needs the host adapter")
        if spec.subnet is None:
            raise bad("subnet_required", "A subnet is required")
        try:
            start = ipaddress.IPv4Address(spec.dhcp.start)
            end = ipaddress.IPv4Address(spec.dhcp.end)
        except ValueError as exc:
            raise bad("bad_dhcp", str(exc)) from exc
        hosts = set(spec.subnet.hosts())
        if start not in hosts or end not in hosts or start > end:
            raise bad("bad_dhcp", "The DHCP range must lie inside the subnet")
        if host is not None and start <= host <= end:
            raise bad("bad_dhcp", f"The DHCP range must not include the host address {host}")
        if spec.kind != "host_only" and spec.gateway_mode != "host":
            raise bad("gateway_nat", "A NAT network's gateway is the host address")
        if spec.gateway_mode == "custom":
            if not spec.gateway_ip:
                raise bad("gateway_required", "Give the gateway address")
            usable(spec.gateway_ip, "Gateway")
    elif spec.gateway not in (None, default_gateway(spec.kind)):
        raise bad("needs_dhcp", "The announced gateway needs DHCP")
