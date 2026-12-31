from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from typing import Any
from xml.etree import ElementTree as ET

import pytest

from kvmstudio.errors import ApiException
from kvmstudio.esxi import details as esxi_details
from kvmstudio.plugin_api import Address, Card, Details
from kvmstudio.pve.vms import RemoteVm
from kvmstudio.services import guest_details

LINUX = {
    "get-osinfo": {"id": "debian", "pretty-name": "Debian 13", "version-id": "13",
                   "kernel-release": "6.12"},
    "get-host-name": {"host-name": "web"},
    "network-get-interfaces": [
        {"name": "lo", "hardware-address": "00:00:00:00:00:00",
         "ip-addresses": [{"ip-address": "127.0.0.1", "prefix": 8}]},
        {"name": "ens3", "hardware-address": "52:54:00:AA:BB:CC",
         "ip-addresses": [{"ip-address": "192.0.2.10", "prefix": 26},
                          {"ip-address": "fe80::1", "prefix": 64}]},
        {"name": "ens4", "hardware-address": "52:54:00:aa:bb:dd"},
    ],
    "get-fsinfo": [{"mountpoint": "/", "name": "sda1", "type": "ext4",
                    "total-bytes": 100, "used-bytes": 40},
                   {"mountpoint": "/mnt", "name": "sdb1", "type": "xfs"}],
}  # fmt: skip
HEAD = "Iface Destination Gateway Flags RefCnt Use Metric Mask MTU Window IRTT\n"
FILES = {
    "/proc/net/route": HEAD
    + "ens3 00000000 010200C0 0003 0 0 100 00000000 0 0 0\n"
    + "ens3 000200C0 00000000 0001 0 0 100 C0FFFFFF 0 0 0\n",
    "/proc/net/ipv6_route": f"{'0' * 32} 00 {'0' * 32} 00 fe80{'0' * 27}9 0 0 0 0 ens3\n",
    "/etc/resolv.conf": "# local\nsearch example.lan\nnameserver 192.0.2.53\n",
}


class Guest:
    goes_on = True

    def __init__(self, answers: dict[str, Any], files: dict[str, str], said: str = "") -> None:
        self.answers, self.files, self.said = answers, files, said

    def query(self, command: str) -> Any:
        if command not in self.answers:
            raise ApiException(409, "guest.files_disabled", command)
        return self.answers[command]

    def read(self, path: str, at: int = 0) -> Iterator[bytes]:
        if path not in self.files:
            raise ApiException(404, "guest.no_file", path)
        yield self.files[path].encode()

    def run(self, command: Sequence[str]) -> tuple[int, str]:
        return (0, self.said) if self.said else (1, "")

    def exists(self, path: str) -> bool:
        return path in self.files

    def write(
        self, path: str, blocks: Iterator[bytes], at: int = 0, size: int | None = None
    ) -> None:
        raise AssertionError("nothing is written")


KNOWN = Details(cards=(Card("52:54:00:aa:bb:cc", "default", "virtio", connected=True),), agent=True)


def test_a_linux_guest_tells_everything() -> None:
    guest = Guest(LINUX, FILES)
    found = guest_details.read(guest, guest, KNOWN)
    assert found.cards == KNOWN.cards
    assert found.system is not None
    assert (found.system.name, found.system.host_name) == (
        "Debian 13",
        "web",
    )
    assert found.interfaces is not None
    ens3, ens4 = found.interfaces
    assert (ens3.name, ens3.mac) == ("ens3", "52:54:00:aa:bb:cc")
    assert [(a.ip, a.prefix, a.mask) for a in ens3.addresses] == [
        ("192.0.2.10", 26, "255.255.255.192"),
        ("fe80::1", 64, ""),
    ]
    assert ens4.addresses == ()
    assert found.gateways == ("192.0.2.1", "fe80::9")
    assert found.dns == ("192.0.2.53",)
    assert found.disks is not None
    assert [(d.mount, d.size, d.used) for d in found.disks] == [
        ("/", 100, 40),
        ("/mnt", None, None),
    ]


def test_unknown_is_not_empty() -> None:
    # A guest without a route nor a DNS server says so; one that forbids the question does not.
    empty = Guest(LINUX, {"/proc/net/route": HEAD, "/etc/resolv.conf": ""})
    found = guest_details.read(empty, empty, KNOWN)
    assert (found.gateways, found.dns) == ((), ())
    closed = Guest({"get-osinfo": LINUX["get-osinfo"]}, {})
    found = guest_details.read(closed, closed, KNOWN)
    assert found.system is not None
    assert (found.interfaces, found.gateways, found.dns, found.disks) == (None,) * 4


def test_the_servers_behind_systemd_resolved() -> None:
    files = FILES | {
        "/etc/resolv.conf": "nameserver 127.0.0.53\n",
        "/run/systemd/resolve/resolv.conf": "nameserver 192.0.2.54\nnameserver 192.0.2.54\n",
    }
    guest = Guest(LINUX, files)
    assert guest_details.read(guest, guest, KNOWN).dns == ("192.0.2.54",)


def test_a_windows_guest() -> None:
    said = json.dumps({"gateways": ["192.0.2.1", "::"], "dns": ["192.0.2.53", "::1%3"]})
    system = {"get-osinfo": {"id": "mswindows", "pretty-name": "Windows 11 Pro"}}
    guest = Guest(system, {}, said)
    found = guest_details.read(guest, guest, KNOWN)
    assert (found.gateways, found.dns) == (("192.0.2.1",), ("192.0.2.53", "::1"))
    refused = Guest(system, {})
    found = guest_details.read(refused, refused, KNOWN)
    assert (found.gateways, found.dns) == (None, None)


@pytest.mark.parametrize(
    "answers",
    [
        {"network-get-interfaces": [{"name": "x", "ip-addresses": [{"ip-address": "no"}]}]},
        {"network-get-interfaces": "text"},
        {"network-get-interfaces": [
            {"name": "x", "ip-addresses": [{"ip-address": "192.0.2.1", "prefix": 99}]}]},
        {"get-fsinfo": [None]},
        {"get-osinfo": []},
    ],
)  # fmt: skip
def test_a_guest_that_lies_is_unknown(answers: dict[str, Any]) -> None:
    guest = Guest(answers, {"/proc/net/route": "\n\x00", "/etc/resolv.conf": "x" * 300_000})
    assert guest_details.read(guest, guest, KNOWN) == KNOWN


GUEST = """<guest><toolsRunningStatus>guestToolsRunning</toolsRunningStatus>
<guestId>debian12_64Guest</guestId><guestFullName>Debian 12</guestFullName><hostName>web</hostName>
<net><network>VM Network</network><macAddress>00:0C:29:AA:BB:CC</macAddress>
<deviceConfigId>4000</deviceConfigId><ipConfig><ipAddress><ipAddress>192.0.2.10</ipAddress>
<prefixLength>26</prefixLength></ipAddress></ipConfig></net>
<net><macAddress>02:42:00:00:00:01</macAddress><deviceConfigId>-1</deviceConfigId></net>
<ipStack><dnsConfig><ipAddress>192.0.2.53</ipAddress></dnsConfig><ipRouteConfig>
<ipRoute><network>0.0.0.0</network><prefixLength>0</prefixLength>
<gateway><ipAddress>192.0.2.1</ipAddress></gateway></ipRoute>
<ipRoute><network>192.0.2.0</network><prefixLength>26</prefixLength><gateway/></ipRoute>
</ipRouteConfig></ipStack>
<disk><diskPath>/</diskPath><capacity>100</capacity><freeSpace>60</freeSpace></disk></guest>"""


class Esxi:
    def __init__(self, guest: str) -> None:
        self.guest = guest

    def get(self, _target: Any, *_paths: str) -> dict[str, ET.Element]:
        return {"guest": ET.fromstring(self.guest)}  # noqa: S314


def test_the_tools_of_an_esxi_guest() -> None:
    vm = RemoteVm(
        vmid=1, name="web", node="esx", state="running", template=False, vcpus=1, memory_mib=512
    )
    known = Details()
    found = esxi_details.read(Esxi(GUEST), vm, known)  # type: ignore[arg-type]
    assert found.agent
    assert found.interfaces is not None
    assert len(found.interfaces) == 1
    assert found.interfaces[0].addresses == (Address("192.0.2.10", 26),)
    assert (found.gateways, found.dns) == (("192.0.2.1",), ("192.0.2.53",))
    assert found.disks is not None
    assert found.disks[0].used == 40
    # The server remembers what tools that stopped had said: not told as if it were true now.
    stopped = GUEST.replace("guestToolsRunning", "guestToolsNotRunning")
    assert esxi_details.read(Esxi(stopped), vm, known) == known  # type: ignore[arg-type]
    quiet = "<guest><toolsRunningStatus>guestToolsRunning</toolsRunningStatus></guest>"
    found = esxi_details.read(Esxi(quiet), vm, known)  # type: ignore[arg-type]
    assert found == Details(agent=True)
