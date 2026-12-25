"""What is wrong with the network of this computer, and with those of the VMs.

Looks and asks, changes nothing. Each result is a code the interface has a text
for, with what to do about it.
"""

from __future__ import annotations

import contextlib
import ipaddress
import re
import socket
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Literal

from ..backend import Backend, BackendError
from ..backend.errors import Unsupported
from ..backend.types import HostCard, HostNetwork, NetworkInfo
from ..errors import ApiException
from .network_map import MappedVm, network_map

Status = Literal["ok", "info", "warn", "fail"]
Part = Literal["host", "networks", "target"]

# Looked up to know whether names are found. Kept for examples, never moved.
KNOWN_NAME = "example.com"
TIMEOUT_S = 4.0

_HOST = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")


@dataclass(frozen=True, slots=True)
class Finding:
    part: Part
    status: Status
    code: str
    # What it is about: a card, a network, a VM, an address.
    about: str = ""
    detail: str = ""


def check_target(host: str, port: int | None) -> str:
    host = host.strip()
    if not host and port is None:
        return ""
    if not _HOST.match(host):
        raise ApiException(422, "net.bad_target", f"invalid name or address: {host}")
    return host


def diagnose(backend: Backend, host: str = "", port: int | None = None) -> list[Finding]:
    host = check_target(host, port)
    state = backend.platform.network_state()
    with ThreadPoolExecutor(max_workers=4) as pool:
        parts = [
            pool.submit(_cards, backend, state),
            pool.submit(_outside, backend, state),
            pool.submit(_networks, backend, state),
        ]
        if host:
            parts.append(pool.submit(_target, backend, host, port))
        return [finding for part in parts for finding in part.result()]


def _host_cards(backend: Backend) -> list[HostCard] | None:
    """None when they cannot be listed: Windows takes Npcap for that, which few computers have."""
    try:
        return backend.networks.host_cards()
    except Unsupported:
        return None


def _cards(backend: Backend, state: HostNetwork) -> list[Finding]:
    addresses = {name: str(address) for name, address in state.addresses}
    found = []
    cards = _host_cards(backend)
    for card in cards or []:
        name = card.description or card.name
        if not card.connected:
            found.append(Finding("host", "info", "card.off", name))
        elif card.name in addresses:
            found.append(Finding("host", "ok", "card.on", name, addresses[card.name]))
        else:
            found.append(Finding("host", "warn", "card.no_address", name))
    if cards is not None and not any(f.status == "ok" for f in found) and not state.gateway:
        found.append(Finding("host", "fail", "card.none"))
    return found


def _outside(backend: Backend, state: HostNetwork) -> list[Finding]:
    found = []
    if state.gateway is None:
        found.append(Finding("host", "fail", "gateway.none"))
    else:
        found.append(_ping(backend, "host", "gateway", state.gateway, "warn"))
    address = _resolve(KNOWN_NAME)
    status: Status = "ok" if address else "fail"
    code = "dns.ok" if address else "dns.silent"
    return [*found, Finding("host", status, code, KNOWN_NAME, address or "")]


def _ping(backend: Backend, part: Part, what: str, address: str, silent: Status) -> Finding:
    try:
        took = backend.platform.ping(address)
    except BackendError:
        return Finding(part, "info", "ping.missing", address)
    if took is None:
        return Finding(part, silent, f"{what}.silent", address)
    return Finding(part, "ok", f"{what}.ok", address, f"{took:g} ms")


def _resolve(name: str) -> str | None:
    """Its address, or None when nothing says it in time: the system may wait longer."""
    answer: list[str] = []

    def ask() -> None:
        with contextlib.suppress(OSError):
            answer.append(str(socket.getaddrinfo(name, None, socket.AF_INET)[0][4][0]))

    asking = threading.Thread(target=ask, name="dns", daemon=True)
    asking.start()
    asking.join(TIMEOUT_S)
    return answer[0] if answer else None


def _target(backend: Backend, host: str, port: int | None) -> list[Finding]:
    address = _resolve(host)
    if address is None:
        return [Finding("target", "fail", "target.unknown", host)]
    # Many computers do not answer a ping, by choice.
    found = [_ping(backend, "target", "target", address, "warn")]
    if port is not None:
        found.append(_port(address, port))
    return found


def _port(address: str, port: int) -> Finding:
    about = f"{address}:{port}"
    try:
        socket.create_connection((address, port), TIMEOUT_S).close()
    except ConnectionRefusedError:
        return Finding("target", "fail", "port.closed", about)
    except OSError:
        return Finding("target", "fail", "port.silent", about)
    return Finding("target", "ok", "port.open", about)


def _networks(backend: Backend, state: HostNetwork) -> list[Finding]:
    networks, vms = network_map(backend)
    cards = {card.name: card for card in _host_cards(backend) or []}
    ours = {n.bridge for n in networks if n.bridge}
    others = [(name, a.network) for name, a in state.addresses if name not in ours]
    here = {name: str(a.ip) for name, a in state.addresses}
    found = []
    for network in networks:
        problems = []
        if not network.active:
            used = any(p.network == network.name for vm in vms for p in vm.plugs)
            off: Status = "warn" if used else "info"
            problems.append(Finding("networks", off, "net.off", network.name))
        elif network.kind == "bridged":
            card = cards.get(network.interface or "")
            if card is None or not card.connected:
                about = network.interface or ""
                problems.append(Finding("networks", "fail", "net.no_card", network.name, about))
            elif card.wireless:
                problems.append(Finding("networks", "warn", "net.wifi", network.name, card.name))
        else:
            problems += _routed(network, state, others, here)
        fine = Finding("networks", "ok", "net.ok", network.name, network.subnet or "")
        found += problems or [fine]
        if network.active:
            found += _addresses(network, vms, backend.networks.leases)
    if state.docker and any(n.kind == "nat" and n.active for n in networks):
        found.append(Finding("networks", "info", "net.docker"))
    return found


def _routed(
    network: NetworkInfo,
    state: HostNetwork,
    others: list[tuple[str, ipaddress.IPv4Network]],
    here: dict[str, str],
) -> list[Finding]:
    """A NAT or host-only network that is started."""
    found = []
    name, bridge = network.name, network.bridge or ""
    subnet = ipaddress.IPv4Network(network.subnet) if network.subnet else None
    for card, other in others:
        if subnet is not None and subnet.overlaps(other):
            found.append(Finding("networks", "fail", "net.overlap", name, f"{card}, {other}"))
    # On Windows the address of the host is held by the network itself: no card shows it.
    if state.bridges and network.host_ip and here.get(bridge) != network.host_ip:
        found.append(Finding("networks", "fail", "net.no_address", name, network.host_ip))
    if network.kind == "nat" and state.forwards is False:
        found.append(Finding("networks", "fail", "net.no_forward", name))
    return found


def _addresses(
    network: NetworkInfo, vms: list[MappedVm], leases: Callable[[str], dict[str, str] | None]
) -> list[Finding]:
    """What its DHCP server gave to the VMs that run."""
    given = leases(network.name) if network.dhcp else None
    found = []
    for vm in vms:
        for plug in vm.plugs if vm.state == "running" else []:
            if plug.network != network.name:
                continue
            about = f"{vm.name} ({network.name})"
            if not plug.connected:
                found.append(Finding("networks", "warn", "vm.unplugged", about))
            elif given is not None:
                address = given.get(plug.mac.lower())
                code = "vm.address" if address else "vm.no_address"
                status: Status = "ok" if address else "warn"
                found.append(Finding("networks", status, code, about, address or ""))
    return found
