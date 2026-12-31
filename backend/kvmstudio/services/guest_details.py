"""What a guest says of itself, through its QEMU agent: only questions, no change.

Each part stands alone. None is what could not be asked, an empty tuple what
the guest answered it has none of.
"""

from __future__ import annotations

import ipaddress
import json
import struct
from collections.abc import Callable
from dataclasses import replace
from itertools import islice
from typing import Any, Protocol, TypeVar

from ..backend.errors import BackendError
from ..errors import ApiException
from ..plugin_api import Address, Details, GuestDisk, GuestSystem, Interface
from .guest_files import GuestFiles, powershell

T = TypeVar("T")
# The guest decides what its files hold.
_LONGEST = 256 * 1024
_WINDOWS = """
$g = @(Get-NetRoute -DestinationPrefix '0.0.0.0/0','::/0' -ErrorAction SilentlyContinue |
    Sort-Object RouteMetric | ForEach-Object NextHop)
$d = @(Get-NetAdapter | Where-Object Status -eq 'Up' | ForEach-Object {
    (Get-DnsClientServerAddress -InterfaceIndex $_.ifIndex).ServerAddresses })
ConvertTo-Json @{ gateways = $g; dns = $d } -Compress
"""


class Guest(Protocol):
    def query(self, command: str) -> Any:
        """A command of the agent without arguments, "guest-" left out."""


def _or_unknown(read: Callable[[], T]) -> T | None:
    try:
        return read()
    # The guest writes these answers: any shape may come.
    except (
        ApiException,
        BackendError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        IndexError,
        struct.error,
    ):
        return None


def addresses(rows: list[tuple[str, int]]) -> tuple[Address, ...]:
    found = []
    for text, prefix in rows:
        ip = ipaddress.ip_address(text.split("%")[0])
        if not 0 <= prefix <= ip.max_prefixlen:
            raise ValueError(prefix)
        found.append(Address(str(ip), prefix))
    return tuple(found)


def _system(guest: Guest) -> GuestSystem:
    told = guest.query("get-osinfo")
    name = _or_unknown(lambda: str(guest.query("get-host-name")["host-name"])) or ""
    return GuestSystem(
        id=str(told.get("id", "")),
        name=str(told.get("pretty-name") or told.get("name") or ""),
        version=str(told.get("version-id") or told.get("version") or ""),
        kernel=str(told.get("kernel-release", "")),
        host_name=name,
    )


def _interfaces(guest: Guest) -> tuple[Interface, ...]:
    found = []
    for card in guest.query("network-get-interfaces"):
        held = addresses(
            [(a["ip-address"], int(a["prefix"])) for a in card.get("ip-addresses") or ()]
        )
        if held and all(ipaddress.ip_address(a.ip).is_loopback for a in held):
            continue
        mac = str(card.get("hardware-address") or "").lower()
        found.append(Interface(str(card["name"]), mac, held))
    return tuple(found)


def _disks(guest: Guest) -> tuple[GuestDisk, ...]:
    return tuple(
        GuestDisk(
            mount=str(row["mountpoint"]),
            device=str(row.get("name", "")),
            file_system=str(row.get("type", "")),
            size=row.get("total-bytes"),
            used=row.get("used-bytes"),
        )
        for row in guest.query("get-fsinfo")
    )


def _text(files: GuestFiles, path: str) -> str:
    held = b""
    for block in islice(files.read(path), 64):
        held += block
        if len(held) > _LONGEST:
            raise ValueError(path)
    return held.decode(errors="replace")


def _linux_gateways(files: GuestFiles) -> tuple[str, ...]:
    rows = []
    for line in _text(files, "/proc/net/route").splitlines()[1:]:
        _card, to, gateway, _flags, _ref, _use, metric, mask, *_ = line.split()
        if int(to, 16) == int(mask, 16) == 0 and int(gateway, 16):
            ip = ipaddress.IPv4Address(struct.pack("<I", int(gateway, 16)))
            rows.append((int(metric), str(ip)))
    found = [ip for _, ip in sorted(rows)]
    # Not there when IPv6 is off.
    for line in (_or_unknown(lambda: _text(files, "/proc/net/ipv6_route")) or "").splitlines():
        to, length, _from, _length, gateway, *_ = line.split()
        if int(to, 16) == int(length, 16) == 0 and int(gateway, 16):
            found.append(str(ipaddress.IPv6Address(int(gateway, 16))))
    return tuple(dict.fromkeys(found))


def _linux_dns(files: GuestFiles) -> tuple[str, ...]:
    # systemd-resolved puts itself in the usual file: its own has the real servers.
    behind = _or_unknown(lambda: _text(files, "/run/systemd/resolve/resolv.conf"))
    text = behind if behind is not None else _text(files, "/etc/resolv.conf")
    rows = [line.split() for line in text.splitlines()]
    return tuple(dict.fromkeys(r[1] for r in rows if len(r) > 1 and r[0] == "nameserver"))


def _windows(files: GuestFiles) -> tuple[tuple[str, ...], tuple[str, ...]]:
    code, said = files.run(powershell(_WINDOWS))
    if code:
        raise ValueError(code)
    told = json.loads(said)

    def ips(key: str) -> tuple[str, ...]:
        held = [ipaddress.ip_address(str(v).split("%")[0]) for v in told[key] if v]
        return tuple(dict.fromkeys(str(ip) for ip in held if not ip.is_unspecified))

    return ips("gateways"), ips("dns")


def read(guest: Guest, files: GuestFiles, known: Details) -> Details:
    """What is known from outside, completed by a guest whose agent answers."""
    system = _or_unknown(lambda: _system(guest))
    gateways = dns = None
    if system is not None and system.id == "mswindows":
        gateways, dns = _or_unknown(lambda: _windows(files)) or (None, None)
    elif system is not None:
        gateways = _or_unknown(lambda: _linux_gateways(files))
        dns = _or_unknown(lambda: _linux_dns(files))
    return replace(
        known,
        system=system,
        interfaces=_or_unknown(lambda: _interfaces(guest)),
        gateways=gateways,
        dns=dns,
        disks=_or_unknown(lambda: _disks(guest)),
    )
