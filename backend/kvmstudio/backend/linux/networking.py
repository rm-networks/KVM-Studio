"""Virtual networks (NAT, host-only, port forwarding) and what the host shows
of its own network: libvirt networks, the helper for root operations."""

from __future__ import annotations

import contextlib
import ipaddress
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import libvirt

from ...config import Config
from ..common.ping import ping
from ..errors import BackendError
from ..types import (
    EnvironmentCheck,
    HostCard,
    HostNetwork,
    HostUsage,
    NetworkInfo,
    NetworkSpec,
    Reservation,
    UpdatePlan,
    UpdateWay,
)
from . import helper_client, timer, updates, usage
from . import networks as net
from .connection import LibvirtConnection
from .errors import facet

if TYPE_CHECKING:
    from ...services.tasks import Task


@facet
class Networks:
    def __init__(self, conn: LibvirtConnection) -> None:
        self._conn = conn

    def all(self) -> list[NetworkInfo]:
        return net.list_networks(self._conn)

    def bridges(self) -> dict[str, str]:
        """Name -> bridge of every network; a network whose bridge cannot be read is left out."""

        def op(c: libvirt.virConnect) -> dict[str, str]:
            found = {}
            for network in c.listAllNetworks():
                with contextlib.suppress(libvirt.libvirtError):
                    found[network.name()] = network.bridgeName()
            return found

        return self._conn.run(op)

    def free_number(self) -> int:
        return net.free_number(self._conn)

    def free_subnet(self, start: int) -> ipaddress.IPv4Network:
        """A /24 that neither the host nor another network uses, from 192.168.<start>.0."""
        return net.free_subnet(self._conn, net.host_subnets(), start)

    def create(self, name: str, number: int, spec: NetworkSpec, *, autostart: bool = True) -> str:
        return net.create_network(self._conn, name, number, spec, autostart=autostart)

    def plan_update(self, name: str, spec: NetworkSpec) -> UpdatePlan:
        return net.plan_update(self._conn, name, spec)

    def update(
        self,
        name: str,
        spec: NetworkSpec,
        *,
        stop_vms: Literal["shutdown", "poweroff"] | None = None,
    ) -> None:
        net.update_network(self._conn, name, spec, stop_vms=stop_vms)

    def host_cards(self) -> list[HostCard]:
        return net.host_cards()

    def set_bridged(self, name: str, card: str) -> None:
        net.set_bridged(self._conn, name, card)

    def rename(self, name: str, new_name: str) -> None:
        net.rename_network(self._conn, name, new_name)
        try:
            rules = self.port_forwards().get(name)
            if not rules:
                return
        except BackendError:
            return  # no helper: nothing was forwarded through it
        try:
            self.set_port_forwards(new_name, rules)
        except BackendError:
            net.rename_network(self._conn, new_name, name)
            raise
        self.set_port_forwards(name, [])

    def set_state(self, name: str, *, active: bool | None, autostart: bool | None) -> None:
        net.set_state(self._conn, name, active=active, autostart=autostart)

    def delete(self, name: str) -> None:
        net.delete_network(self._conn, name)

    def reservations(self, name: str) -> list[Reservation]:
        return net.reservations(self._conn, name)

    def set_reservations(self, name: str, wanted: list[Reservation]) -> None:
        net.set_reservations(self._conn, name, wanted)

    def leases(self, name: str) -> dict[str, str] | None:
        return net.leases(self._conn, name)

    def restore_defaults(self) -> list[str]:
        """The default networks made again where they are missing; their names."""
        return net.restore_defaults(self._conn)

    def port_forwards(self) -> dict[str, list[dict[str, Any]]]:
        """Forwarding rules of every network, as the helper keeps them."""
        found = helper_client.call("list_port_forwards", {}).get("networks", {})
        return {str(k): list(v) for k, v in found.items()}

    def set_port_forwards(self, name: str, rules: list[dict[str, Any]]) -> None:
        """Root operation: the helper checks every rule and asks for the password."""
        helper_client.call("set_port_forwards", {"network": name, "rules": rules})


class Platform:
    """What the host offers without a hypervisor: its addresses, its ports, its firewall."""

    def __init__(self) -> None:
        self._meter = usage.UsageMeter()

    def host_addresses(self) -> list[str]:
        return net.host_addresses()

    def usage(self, folder: Path) -> HostUsage:
        return self._meter.usage(folder)

    def listening_ports(self) -> dict[str, list[int]]:
        return net.listening_ports()

    def network_state(self) -> HostNetwork:
        return net.host_network()

    def ping(self, address: str) -> float | None:
        return ping(shutil.which("ping"), address)

    def open_lan_port(self, port: int) -> str | None:
        """Let the local network reach port; the firewall that was opened, if any."""
        opened = helper_client.call("lan_port", {"open": True, "port": port})
        firewall = opened.get("firewall")
        return str(firewall) if firewall is not None else None

    def work_when_closed(self, wanted: bool) -> None:
        """Whether the system starts `kvm-studio --scheduled` from time to time."""
        timer.enable(wanted)

    def environment_checks(self, config: Config, config_path: Path) -> list[EnvironmentCheck]:
        """The configuration and the host, as `kvm-studio --check` reports them."""
        from .check import run_checks

        return run_checks(config, config_path)

    def update_way(self) -> UpdateWay:
        return updates.way()

    def update_command(self) -> str:
        return updates.command()

    def update_progress(self) -> Literal["", "running", "failed"]:
        return updates.progress()

    def update_to(self, version: str) -> Callable[[Task], dict[str, Any]]:
        """The repository only holds the latest version."""
        del version
        return updates.update

    def uninstall_in_terminal(self, config: Config) -> int:
        """`kvm-studio --uninstall`: the uninstall assistant's questions, in a terminal."""
        from .uninstall_cli import run

        return run(config)

    def close_lan_port(self) -> None:
        """Take back what open_lan_port opened (asks for no password)."""
        helper_client.call("close_lan_port", {})
