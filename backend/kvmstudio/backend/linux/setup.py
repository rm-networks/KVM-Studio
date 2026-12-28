"""First-run assistant: host checks, libvirt group, default networks."""

from __future__ import annotations

import grp
import ipaddress
import logging
import os
import pwd
import shutil
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import libvirt

from ..common.network_rules import bridged_default
from ..errors import BackendError, Unsupported
from ..types import Check, DefaultNetwork, DriverName, GroupState
from . import helper_client
from . import networks as net
from .check import network_manager_rule
from .connection import LibvirtConnection
from .errors import facet
from .host_kvm import kvm_state
from .sandbox import host_group, in_flatpak
from .uninstall import installed_from_package

LIBVIRT_GROUP = "libvirt"

if TYPE_CHECKING:
    from ...services.tasks import Task

log = logging.getLogger(__name__)


def host_checks(conn: LibvirtConnection, root: Path = Path("/")) -> list[Check]:
    state = kvm_state(root)
    checks = [Check("cpu", "ok" if state.vendor else "warn", state.vendor or "")]
    if state.problem in (None, "dev_kvm_denied"):
        checks.append(Check("kvm", "ok", state.module or "kvm"))
    else:
        checks.append(Check("kvm", "fail", state.problem or ""))
    if state.module is None or state.nested is not None:  # else it cannot be read from here
        checks.append(Check("nested", "ok" if state.nested else "warn", state.module or ""))

    try:
        info = conn.host_info()
        checks.append(Check("libvirt", "ok", f"libvirt {info.libvirt_version} ({info.uri})"))
    except libvirt.libvirtError as exc:
        checks.append(Check("libvirt", "fail", exc.get_error_message() or str(exc)))
    return checks


# What the package depends on, by the command it brings.
PROGRAMS = ("qemu-img", "xorriso", "ssh", "nft", "setfacl", "swtpm", "openssl")


def installation_checks() -> list[Check]:
    """What KVM Studio needs around it. A Flatpak brings its own and has no helper."""
    if in_flatpak():
        return []
    # Debian keeps some of them out of the path of an ordinary account.
    path = os.pathsep.join((os.environ.get("PATH", os.defpath), "/usr/sbin", "/sbin"))
    missing = [name for name in PROGRAMS if shutil.which(name, path=path) is None]
    checks = [Check("programs", "warn" if missing else "ok", ", ".join(missing))]
    if installed_from_package():
        there = Path(helper_client.socket_path()).exists()
        checks.append(Check("helper", "ok" if there else "warn", "kvmstudio-helper.socket"))
        rule = network_manager_rule()
        if rule is not None:
            checks.append(Check("networkmanager", rule.level, ""))
    return checks


def libvirt_group_state(uri: str) -> GroupState:
    """Membership of the current account: in this session, or only after a new login."""
    if uri.rstrip("/").endswith("/session"):
        return "not_needed"
    if in_flatpak():
        members = host_group(LIBVIRT_GROUP)
        if members is None:
            return "no_group"
        return "member" if pwd.getpwuid(os.getuid()).pw_name in members else "not_member"
    try:
        group = grp.getgrnam(LIBVIRT_GROUP)
    except KeyError:
        return "no_group"
    if os.getuid() == 0 or group.gr_gid in os.getgroups():
        return "member"
    name = pwd.getpwuid(os.getuid()).pw_name
    if name in group.gr_mem:
        return "relogin"
    return "not_member"


def _existing(networks: list[net.NetworkInfo], name: str) -> net.NetworkInfo | None:
    return next((n for n in networks if n.name == name or n.bridge == name), None)


def default_networks(
    conn: LibvirtConnection, host: Iterable[tuple[str, ipaddress.IPv4Network]] | None = None
) -> list[DefaultNetwork]:
    """The bridged, the host-only and the NAT networks: present, or as they would be."""
    host = list(net.host_subnets() if host is None else host)
    networks = net.list_networks(conn)
    plan = [bridged_default(networks, net.host_cards())]
    for name, (kind, _number) in net.DEFAULTS.items():
        found = _existing(networks, name)
        if found is not None:
            plan.append(DefaultNetwork(name, kind, found.subnet, True))
        else:
            subnet = net.free_subnet(conn, host, net.DEFAULT_SUBNET_STARTS[name])
            plan.append(DefaultNetwork(name, kind, str(subnet), False))
    return plan


def create_default_networks(
    conn: LibvirtConnection, host: Iterable[tuple[str, ipaddress.IPv4Network]] | None = None
) -> list[str]:
    """Create the missing default networks; existing ones are left as they are."""
    host = list(net.host_subnets() if host is None else host)
    created = []
    for name, (kind, number) in net.DEFAULTS.items():
        if _existing(net.list_networks(conn), name) is not None:
            continue
        subnet = net.free_subnet(conn, host, net.DEFAULT_SUBNET_STARTS[name])
        spec = net.NetworkSpec(kind, subnet, True, net.default_dhcp(subnet))
        net.create_network(conn, name, number, spec, host=host)
        created.append(name)
    try:
        return [*net.add_bridged_default(conn), *created]
    except (BackendError, libvirt.libvirtError) as exc:
        # The first start goes on: the network editor says why when asked.
        log.warning("no bridged network: %s", exc)
        return created


@facet
class Setup:
    def __init__(self, conn: LibvirtConnection) -> None:
        self._conn = conn

    def account(self) -> str:
        """The name of the account running KVM Studio."""
        return pwd.getpwuid(os.getuid()).pw_name

    def host_checks(self) -> list[Check]:
        """Processor, KVM, nested virtualization, libvirt, and what goes with them."""
        return [*host_checks(self._conn), *installation_checks()]

    def account_access(self) -> GroupState:
        """Whether this account may use the hypervisor (the libvirt group)."""
        state = libvirt_group_state(self._conn.uri)
        # Added since this session was opened, but its sockets may be open to it already.
        return "member" if state == "relogin" and self._reachable() else state

    def _reachable(self) -> bool:
        try:
            self._conn.host_info()
        except libvirt.libvirtError:
            return False
        return True

    def grant_account_access(self) -> GroupState:
        """Start libvirt if needed and give this account access (password asked by polkit)."""
        state = self.account_access()
        if state == "not_needed" or (state == "member" and self._reachable()):
            return "member"
        helper_client.call("join_libvirt", {})
        return self.account_access()

    def default_networks(self) -> list[DefaultNetwork]:
        """The usual networks: present, or as they would be made."""
        return default_networks(self._conn)

    def create_default_networks(self) -> list[str]:
        """Create the missing default networks; their names."""
        return create_default_networks(self._conn)

    def install_driver(self, name: DriverName) -> Callable[[Task], dict[str, Any]]:
        raise Unsupported("driver.unknown", f"{name}: only on Windows")
