"""A virtual network: a QEMU process without a machine, used as a switch.

Each card of a running VM reaches it through a socket of the user's private
folder. Inside, a hub joins the cards and, on a network with an address, QEMU's
user mode network gives DHCP, DNS and NAT. This needs no driver, no service
and no administrator rights, and nothing on the host's own network changes.
"""

from __future__ import annotations

import contextlib
import ipaddress
import re
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..errors import Conflict, Failed
from . import process, router, wire
from .command import Sockets
from .qmp import Qmp, QmpClosed, QmpError

HUB = 1
UPLINK = "uplink"
ROUTER = "router"
# Where slirp reads the settings of its DHCP server (slirp-dhcp.patch).
DHCP_FILE = "KVMSTUDIO_DHCP"
LISTEN_S = 10.0
LISTEN_POLL_S = 0.005


@dataclass(frozen=True, slots=True)
class Forward:
    proto: str
    host_address: str
    host_port: int
    vm_ip: str
    vm_port: int

    def rule(self) -> str:
        return f"{self.proto}:{self.host_address}:{self.host_port}-{self.vm_ip}:{self.vm_port}"

    def listener(self) -> str:
        return f"{self.proto}:{self.host_address}:{self.host_port}"


@dataclass(frozen=True, slots=True)
class Uplink:
    """The address, DHCP and NAT of a network."""

    subnet: ipaddress.IPv4Network
    host: ipaddress.IPv4Address
    dns: ipaddress.IPv4Address
    dhcp_start: ipaddress.IPv4Address
    # A host-only network: the VMs reach neither the host nor anything beyond.
    isolated: bool
    # A routed network: the address of the VMs' gateway, and its card.
    router: ipaddress.IPv4Interface | None = None
    router_mac: bytes = b""

    def netdev(self) -> dict[str, Any]:
        return {
            "type": "user",
            "id": UPLINK,
            "ipv6": False,
            "net": str(self.subnet),
            "host": str(self.host),
            "dns": str(self.dns),
            "dhcpstart": str(self.dhcp_start),
            "restrict": self.isolated,
        }


@dataclass(frozen=True, slots=True)
class Joined:
    """A card of the computer, which the network is one with (see wire.py)."""

    device: str
    mac: bytes


class Switch:
    def __init__(self, qmp: Qmp, control: Path) -> None:
        self._qmp = qmp
        self._wire: subprocess.Popen[bytes] | None = None
        self._control = control
        self._sockets = control.parent

    @classmethod
    def start(
        cls,
        program: str,
        control: Path,
        log: Path,
        uplink: Uplink | Joined | None,
        on_close: Callable[[], None] | None = None,
        *,
        filtered: bool = False,
        dhcp: Path | None = None,
    ) -> Switch:
        """filtered: its cards may have VLANs. dhcp: the settings of its DHCP server."""
        args = [program, "-machine", "none", "-nodefaults", "-no-user-config", "-display", "none"]
        args += ["-chardev", f"socket,id=control,path={str(control).replace(',', ',,')},"
                 "server=on,wait=off", "-mon", "chardev=control,mode=control"]  # fmt: skip
        settings = {DHCP_FILE: str(dhcp)} if dhcp is not None else None
        qmp = process.launch(args, control, log, on_close=on_close, settings=settings)
        switch = cls(qmp, control)
        try:
            if isinstance(uplink, Joined):
                switch.join(uplink, control.with_suffix(".u"))
            else:
                switch.set_uplink(uplink, filtered=filtered)
        except Failed:
            switch.stop()
            raise
        return switch

    @property
    def closed(self) -> bool:
        return self._qmp.closed

    def set_uplink(self, uplink: Uplink | None, *, filtered: bool = False) -> None:
        """Change the address, DHCP and NAT; the cards stay plugged."""
        untagged: tuple[int, ...] | None = () if filtered else None
        self._leave(UPLINK)
        self._leave(ROUTER)
        if uplink is None:
            return
        self._join(UPLINK, uplink.netdev(), untagged)
        if uplink.router is not None:
            path = self._control.with_suffix(".r")
            with contextlib.suppress(FileNotFoundError):
                path.unlink()
            self._join(ROUTER, _listening(ROUTER, path), untagged)
            command = router.command(path, uplink.router_mac, uplink.router)
            self._wire = process.accompany(command, path.parent, path.with_suffix(".router.log"))

    def join(self, card: Joined, path: Path) -> None:
        with contextlib.suppress(FileNotFoundError):
            path.unlink()
        self._join(UPLINK, _listening(UPLINK, path))
        self._wire = process.accompany(
            wire.command(path, card.device, card.mac), path.parent, path.with_suffix(".wire.log")
        )

    @classmethod
    def find(cls, control: Path, on_close: Callable[[], None] | None = None) -> Switch | None:
        qmp = process.attach(control, on_close=on_close)
        return cls(qmp, control) if qmp is not None else None

    def _join(
        self, name: str, netdev: dict[str, Any], vlans: tuple[int, ...] | None = None
    ) -> None:
        """Create a network end and plug it into the hub (vlans: see plug)."""
        try:
            self._qmp.execute("netdev_add", **netdev)
            if netdev["type"] == "stream":
                self._wait_for_listening(name)
            self._plug_in(name, vlans)
        except (QmpError, QmpClosed) as exc:
            raise Failed("libvirt.error", str(exc)) from exc

    def _plug_in(self, name: str, vlans: tuple[int, ...] | None) -> None:
        port: dict[str, Any] = {"id": f"hub-{name}", "hubid": HUB, "netdev": name}
        if vlans is not None:
            port["vlans"] = list(vlans)
        self._qmp.execute("netdev_add", type="hubport", **port)

    def _wait_for_listening(self, name: str) -> None:
        """QEMU says yes before it listens, and ends if a frame or a removal comes first."""
        state = re.compile(rf"\b{re.escape(name)}: index=\d+,type=stream,(.*)")
        end = time.monotonic() + LISTEN_S
        while True:
            found = state.search(self._monitor("info network"))
            said = found[1].strip() if found else "gone"
            if said != "initializing":
                break
            if time.monotonic() > end:
                raise Failed("libvirt.error", f"{name}: not listening after {LISTEN_S:.0f} s")
            time.sleep(LISTEN_POLL_S)
        if said == "gone" or said.startswith("error"):
            self._leave(name)
            raise Failed("libvirt.error", f"{name}: {said}")

    def _leave(self, name: str) -> None:
        for part in (f"hub-{name}", name):
            # Not there: nothing to take out.
            with contextlib.suppress(QmpError, QmpClosed):
                self._qmp.execute("netdev_del", id=part)

    def plug(self, mac: str, vlans: tuple[int, ...] | None = None) -> None:
        """Listen for the card; its VM connects by itself, now or when it starts.

        vlans: those of the card, none for the untagged part of a network with VLANs;
        None when the network has none.
        """
        path = Sockets(self._sockets, "").card(mac)
        with contextlib.suppress(OSError):
            path.unlink()
        self._join(_end(mac), _listening(_end(mac), path), vlans)

    def set_vlans(self, mac: str, vlans: tuple[int, ...] | None) -> None:
        """The same for a card already there, whose VM stays connected."""
        try:
            self._qmp.execute("netdev_del", id=f"hub-{_end(mac)}")
            self._plug_in(_end(mac), vlans)
        except (QmpError, QmpClosed) as exc:
            raise Failed("libvirt.error", str(exc)) from exc

    def unplug(self, mac: str) -> None:
        self._leave(_end(mac))
        with contextlib.suppress(OSError):
            Sockets(self._sockets, "").card(mac).unlink()

    def forward(self, rule: Forward) -> None:
        said = self._monitor(f"hostfwd_add {UPLINK} {rule.rule()}")
        if said:
            # The only reason left once the rule was checked: the port is taken.
            raise Conflict("net.forward_failed", f"{rule.listener()}: {said}")

    def unforward(self, rule: Forward) -> None:
        self._monitor(f"hostfwd_remove {UPLINK} {rule.listener()}")

    def _monitor(self, line: str) -> str:
        try:
            said = self._qmp.execute("human-monitor-command", **{"command-line": line})
        except (QmpError, QmpClosed) as exc:
            raise Failed("libvirt.error", str(exc)) from exc
        return str(said).strip()

    def stop(self) -> None:
        with contextlib.suppress(QmpError, QmpClosed):
            self._qmp.execute("quit")
        self._qmp.close()
        if self._wire is not None:
            with contextlib.suppress(subprocess.TimeoutExpired):
                self._wire.wait(5)

    def release(self) -> None:
        """Leave it running, for the VMs that use it."""
        self._qmp.close()


def _listening(name: str, path: Path) -> dict[str, Any]:
    return {
        "type": "stream",
        "id": name,
        "server": True,
        "addr": {"type": "unix", "path": str(path)},
    }


def _end(mac: str) -> str:
    return f"card-{mac.replace(':', '')}"
