"""Whether the networks of a lab hold together: read from their settings, asks nothing.

What the network of this computer does right now is another question, answered
by `net_check`. Each result is a code the interface has a text for.
"""

from __future__ import annotations

import ipaddress
from collections import defaultdict
from dataclasses import dataclass

from ..backend.types import NetworkInfo
from .lab_map import LabMap, MapNic, MapVm
from .net_check import Status

_WEIGHT: dict[Status, int] = {"fail": 0, "warn": 1, "info": 2, "ok": 3}


@dataclass(frozen=True, slots=True)
class LabFinding:
    status: Status
    code: str
    # A network, or a VM and its network.
    about: str = ""
    detail: str = ""


def check(lab: LabMap) -> list[LabFinding]:
    known = {n.name: n for n in lab.networks}
    plugs: dict[str, list[tuple[MapVm, MapNic]]] = defaultdict(list)
    found: list[LabFinding] = []
    for vm in lab.vms:
        if not vm.nics:
            found.append(LabFinding("info", "vm_alone", vm.name))
        for nic in vm.nics:
            if nic.network is None:
                continue
            if nic.network not in known:
                found.append(LabFinding("fail", "no_network", vm.name, nic.network))
                continue
            plugs[nic.network].append((vm, nic))
            found += _card(vm, nic, known[nic.network])
    found += _overlaps(lab.networks, set(plugs))
    for name, cards in sorted(plugs.items()):
        found += _network(known[name], cards, lab)
    if not found:
        return [LabFinding("ok", "fine")]
    return sorted(found, key=lambda f: _WEIGHT[f.status])


def _card(vm: MapVm, nic: MapNic, network: NetworkInfo) -> list[LabFinding]:
    about = f"{vm.name} ({network.name})"
    found = []
    if not network.active:
        on = vm.state == "running"
        found.append(LabFinding("fail" if on else "warn", "net_off", about))
    if not nic.connected:
        found.append(LabFinding("info", "unplugged", about))
    if nic.vlans and not network.vlans:
        # Looks apart in the settings, and is not.
        found.append(LabFinding("fail", "vlan_ignored", about, _numbers(nic.vlans)))
    return found


def _numbers(vlans: tuple[int, ...]) -> str:
    return ", ".join(str(v) for v in vlans)


def _overlaps(networks: list[NetworkInfo], used: set[str]) -> list[LabFinding]:
    found = []
    nets = [(n, ipaddress.IPv4Network(n.subnet, strict=False)) for n in networks if n.subnet]
    for i, (first, a) in enumerate(nets):
        for second, b in nets[i + 1 :]:
            if a.overlaps(b) and {first.name, second.name} & used:
                names = f"{first.name}, {second.name}"
                found.append(LabFinding("fail", "overlap", names, f"{a}, {b}"))
    return found


def _network(
    network: NetworkInfo, cards: list[tuple[MapVm, MapNic]], lab: LabMap
) -> list[LabFinding]:
    found = []
    name = network.name
    by_mac: dict[str, set[str]] = defaultdict(set)
    for vm, nic in cards:
        by_mac[nic.mac.lower()].add(vm.name)
    for mac, names in by_mac.items():
        if len(names) > 1:
            found.append(LabFinding("fail", "same_mac", name, f"{', '.join(sorted(names))}: {mac}"))
    if network.vlans:
        found += _vlans(name, [nic.vlans for _vm, nic in cards if nic.vlans])
    if network.kind == "host_only" and network.dhcp is None:
        found.append(LabFinding("info", "no_dhcp", name))
    if network.kind == "routed":
        found.append(LabFinding("info", "route_back", name, network.subnet or ""))
    kept = lab.reservations.get(name, [])
    if network.subnet:
        subnet = ipaddress.IPv4Network(network.subnet, strict=False)
        for row in kept:
            if ipaddress.IPv4Address(row.ip) not in subnet:
                found.append(LabFinding("fail", "reserved_outside", name, row.ip))
    if network.gateway == "custom" and network.gateway_ip not in {r.ip for r in kept}:
        # The machine that holds it may well have a fixed address of its own.
        found.append(LabFinding("info", "gateway", name, network.gateway_ip or ""))
    return found


def _vlans(name: str, cards: list[tuple[int, ...]]) -> list[LabFinding]:
    found = []
    routed = {v for vlans in cards if len(vlans) > 1 for v in vlans}
    for vlan in sorted({v for vlans in cards for v in vlans}):
        members = sum(1 for vlans in cards if vlan in vlans)
        if members == 1:
            found.append(LabFinding("warn", "vlan_alone", name, str(vlan)))
        elif vlan not in routed:
            found.append(LabFinding("info", "vlan_closed", name, str(vlan)))
    return found
