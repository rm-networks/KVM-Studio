"""Virtual networks: every libvirt network is listed and can be edited.

KVM Studio creates its own networks with a bridge named kvmnetN, which the
packaged NetworkManager rule hides from the desktop. Host-only networks have
no <forward>; NAT networks use <forward mode='nat'/>. The bridged network
gives each VM card a macvtap over a card of the host, whose own settings are
not touched. libvirt's DHCP server
needs an address on the bridge, so DHCP implies the host adapter.
"""

from __future__ import annotations

import contextlib
import fcntl
import ipaddress
import socket
import struct
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Literal

import libvirt
from lxml import etree

from ..common.network_rules import (
    NAME_RE,
    RESERVED_NUMBERS,
    bridged_default,
    check_card,
    check_reservations,
    check_spec,
    fit_range,
)
from ..errors import Conflict, Invalid, Unsupported
from ..types import (
    BRIDGE_PREFIX,
    DEFAULT_SUBNET_STARTS,
    DEFAULTS,
    MAX_NUMBER,
    DhcpRange,
    GatewayMode,
    HostCard,
    HostNetwork,
    NetworkInfo,
    NetworkSpec,
    Reservation,
    UpdatePlan,
    default_dhcp,
    default_gateway,
)
from ..types import NetworkKind as Kind
from .connection import VLAN_VERSION, LibvirtConnection

DNSMASQ_NS = "http://libvirt.org/schemas/network/dnsmasq/1.0"
# Clean shutdown of the VMs of a network about to restart.
SHUTDOWN_WAIT_S = 60
DEFAULT_KINDS = ("host_only", "nat", "routed")


_PARSER = etree.XMLParser(resolve_entities=False, remove_blank_text=True)


# XML


def _ipv4_element(root: etree._Element) -> etree._Element | None:
    for ip in root.iterfind("ip"):
        if ip.get("family", "ipv4") == "ipv4":
            return ip
    return None


def _interface(ip: etree._Element) -> ipaddress.IPv4Interface | None:
    address = ip.get("address")
    if not address:
        return None
    try:
        if prefix := ip.get("prefix"):
            return ipaddress.IPv4Interface(f"{address}/{prefix}")
        return ipaddress.IPv4Interface(f"{address}/{ip.get('netmask', '255.255.255.0')}")
    except ValueError:
        return None


def parse(
    xml: str,
) -> tuple[str, Kind, str | None, str | None, ipaddress.IPv4Interface | None, DhcpRange | None]:
    """(uuid, kind, forward mode, bridge, host interface, dhcp) from network XML."""
    root = etree.fromstring(xml.encode(), parser=_PARSER)
    forward = root.find("forward")
    mode = forward.get("mode", "nat") if forward is not None else None
    kinds: dict[str | None, Kind] = {None: "host_only", "nat": "nat", "route": "routed"}
    kind = kinds.get(mode, "other")
    if (
        mode == "bridge"
        and root.find("bridge") is None
        and root.find("forward/interface") is not None
    ):
        kind = "bridged"
    bridge = root.find("bridge")
    ip = _ipv4_element(root)
    iface = _interface(ip) if ip is not None else None
    dhcp = None
    if ip is not None and (rng := ip.find("dhcp/range")) is not None:
        dhcp = DhcpRange(rng.get("start", ""), rng.get("end", ""))
    return (
        root.findtext("uuid", ""),
        kind,
        mode,
        bridge.get("name") if bridge is not None else None,
        iface,
        dhcp,
    )


def has_vlans(root: etree._Element) -> bool:
    bridge = root.find("bridge")
    return bridge is not None and bridge.get("macTableManager") == "libvirt"


def has_vlans_xml(xml: str) -> bool:
    return has_vlans(etree.fromstring(xml.encode(), parser=_PARSER))


def check_vlans(c: libvirt.virConnect, wanted: bool) -> None:
    if wanted and c.getLibVersion() < VLAN_VERSION:
        raise Unsupported("net.vlans_old", "VLANs need libvirt 11.0 or later")


def bridged_card(xml: str) -> str | None:
    card = etree.fromstring(xml.encode(), parser=_PARSER).find("forward/interface")
    return card.get("dev") if card is not None else None


def bridged_xml(name: str, card: str, uuid: str | None = None) -> str:
    root = etree.Element("network")
    etree.SubElement(root, "name").text = name
    if uuid:
        etree.SubElement(root, "uuid").text = uuid
    forward = etree.SubElement(root, "forward", mode="bridge")
    etree.SubElement(forward, "interface", dev=card)
    return etree.tostring(root, pretty_print=True).decode()


def _router_option(value: str | None) -> tuple[GatewayMode, str | None] | None:
    """Our dnsmasq option for the announced gateway, read back."""
    if not value:
        return None
    for prefix in ("dhcp-option=option:router", "dhcp-option=3"):
        if value == prefix:
            return "none", None
        if value.startswith(prefix + ","):
            return "custom", value.split(",", 1)[1]
    return None


def parse_gateway(xml: str) -> tuple[GatewayMode, str | None]:
    """Gateway announced by DHCP (from the dnsmasq options)."""
    root = etree.fromstring(xml.encode(), parser=_PARSER)
    kind = "nat" if root.find("forward") is not None else "host_only"
    gateway: tuple[GatewayMode, str | None] = (default_gateway(kind), None)
    for option in root.iterfind(f"{{{DNSMASQ_NS}}}options/{{{DNSMASQ_NS}}}option"):
        if found := _router_option(option.get("value")):
            gateway = found
    ip = _ipv4_element(root)
    if gateway[0] == "custom" and ip is not None and ip.get("address") == gateway[1]:
        gateway = ("host", None)
    return gateway


def _set_router_option(root: etree._Element, spec: NetworkSpec) -> None:
    """Keep other dnsmasq options; ours says which gateway DHCP announces."""
    options = root.find(f"{{{DNSMASQ_NS}}}options")
    if options is not None:
        for option in options.findall(f"{{{DNSMASQ_NS}}}option"):
            if _router_option(option.get("value")):
                options.remove(option)
    wanted = None
    if spec.kind == "host_only" and spec.dhcp is not None:
        # "none" is libvirt's own default there (it writes dhcp-option=3).
        if spec.gateway_mode == "host":
            wanted = f"dhcp-option=option:router,{spec.host_address()}"
        elif spec.gateway_mode == "custom":
            wanted = f"dhcp-option=option:router,{spec.gateway_ip}"
    if wanted:
        if options is None:
            options = etree.SubElement(
                root, f"{{{DNSMASQ_NS}}}options", nsmap={"dnsmasq": DNSMASQ_NS}
            )
        etree.SubElement(options, f"{{{DNSMASQ_NS}}}option", value=wanted)
    if options is not None and len(options) == 0:
        root.remove(options)


def apply_spec(xml: str | None, name: str, bridge: str, spec: NetworkSpec) -> str:
    """Network XML for spec, keeping whatever else an existing definition holds."""
    if xml is None:
        root = etree.Element("network")
        etree.SubElement(root, "name").text = name
        etree.SubElement(root, "bridge", name=bridge, stp="on", delay="0")
    else:
        root = etree.fromstring(xml.encode(), parser=_PARSER)
        root.find("name").text = name  # type: ignore[union-attr]
    for old in root.findall("forward"):
        root.remove(old)
    if (own := root.find("bridge")) is not None and spec.vlans != has_vlans(root):
        # The bridge only keeps the VLANs apart when libvirt fills its address
        # table. It then knows no other address than those of the cards.
        if spec.vlans:
            own.set("macTableManager", "libvirt")
        else:
            del own.attrib["macTableManager"]
    # Static hosts set with virsh are the administrator's: they stay.
    kept_hosts: list[etree._Element] = []
    for old in [ip for ip in root.findall("ip") if ip.get("family", "ipv4") == "ipv4"]:
        kept_hosts += old.findall("dhcp/host")
        root.remove(old)
    if spec.kind != "host_only":
        bridge_el = root.find("bridge")
        position = list(root).index(bridge_el) if bridge_el is not None else len(root)
        root.insert(
            position, etree.Element("forward", mode="nat" if spec.kind == "nat" else "route")
        )
    if spec.host_adapter and spec.subnet is not None:
        host = spec.host_address()
        ip = etree.Element("ip", address=str(host), netmask=str(spec.subnet.netmask))
        # Before the dnsmasq options, which libvirt wants last.
        options = root.find(f"{{{DNSMASQ_NS}}}options")
        if options is not None:
            options.addprevious(ip)
        else:
            root.append(ip)
        if spec.dhcp is not None:
            dhcp = etree.SubElement(ip, "dhcp")
            etree.SubElement(dhcp, "range", start=spec.dhcp.start, end=spec.dhcp.end)
            for host_el in kept_hosts:
                address = host_el.get("ip")
                if address and ipaddress.IPv4Address(address) in spec.subnet:
                    dhcp.append(host_el)
    _set_router_option(root, spec)
    return etree.tostring(root, pretty_print=True).decode()


# Host side


def host_cards(sys_net: Path = Path("/sys/class/net"), proc: str = "/proc/net") -> list[HostCard]:
    """Real cards, bonds and VLANs; not what a bridge already holds, nor virtual ones."""
    default = None
    with contextlib.suppress(OSError):
        routes = [line.split() for line in Path(f"{proc}/route").read_text().splitlines()[1:]]
        defaults = [(int(r[6]), r[0]) for r in routes if len(r) > 7 and r[1] == r[7] == "00000000"]
        default = min(defaults)[1] if defaults else None
    cards = []
    for path in sorted(sys_net.iterdir()):
        kind = next((k for k in ("bonding", "bridge") if (path / k).is_dir()), None)
        vlan = Path(proc, "vlan", path.name).exists()
        real = (path / "device").exists() or kind == "bonding" or vlan
        if not real or (path / "brport").exists() or (path / "master").exists():
            continue
        state = ""
        with contextlib.suppress(OSError):
            state = (path / "operstate").read_text().strip()
        cards.append(
            HostCard(
                name=path.name,
                description="",
                wireless=(path / "wireless").exists() or (path / "phy80211").exists(),
                connected=state == "up",
                default=path.name == default,
            )
        )
    return sorted(cards, key=lambda c: (not c.default, c.wireless, not c.connected, c.name))


def host_interfaces() -> list[tuple[str, ipaddress.IPv4Interface]]:
    """IPv4 address of each host interface (the primary one), read with ioctls."""
    siocgifaddr, siocgifnetmask = 0x8915, 0x891B
    result = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        for _index, name in socket.if_nameindex():
            request = struct.pack("256s", name[:15].encode())
            try:
                addr = socket.inet_ntoa(fcntl.ioctl(sock.fileno(), siocgifaddr, request)[20:24])
                mask = socket.inet_ntoa(fcntl.ioctl(sock.fileno(), siocgifnetmask, request)[20:24])
            except OSError:
                continue  # no IPv4 address
            interface = ipaddress.IPv4Interface(f"{addr}/{mask}")
            if not interface.is_loopback:
                result.append((name, interface))
    return result


def host_subnets() -> list[tuple[str, ipaddress.IPv4Network]]:
    return [(name, interface.network) for name, interface in host_interfaces()]


def host_network(proc: str = "/proc") -> HostNetwork:
    """How this computer is joined to its networks, as the kernel tells it."""
    gateways = []
    with contextlib.suppress(OSError):
        for line in Path(f"{proc}/net/route").read_text().splitlines()[1:]:
            fields = line.split()
            if len(fields) > 7 and fields[1] == fields[7] == "00000000" and fields[2] != fields[1]:
                gateways.append((int(fields[6]), bytes.fromhex(fields[2])[::-1]))
    forwards = None
    with contextlib.suppress(OSError):
        forwards = Path(f"{proc}/sys/net/ipv4/ip_forward").read_text().strip() == "1"
    return HostNetwork(
        addresses=host_interfaces(),
        gateway=str(ipaddress.IPv4Address(min(gateways)[1])) if gateways else None,
        bridges=True,
        forwards=forwards,
        docker="docker0" in interface_names(),
    )


def leases(conn: LibvirtConnection, name: str) -> dict[str, str] | None:
    def op(c: libvirt.virConnect) -> dict[str, str] | None:
        net = c.networkLookupByName(name)
        try:
            given = net.DHCPLeases()
        except libvirt.libvirtError:
            return None  # no DHCP server there
        return {str(g["mac"]).lower(): str(g["ipaddr"]) for g in given if g.get("mac")}

    return conn.run(op)


def host_addresses() -> list[str]:
    """IPv4 addresses other machines may reach the host on (not VM bridges)."""
    virtual = ("kvmnet", "ks-", "vnet", "virbr", "macvtap", "docker", "veth")
    addresses = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        for _index, name in socket.if_nameindex():
            if name.startswith(virtual):
                continue
            request = struct.pack("256s", name[:15].encode())
            try:
                addr = socket.inet_ntoa(fcntl.ioctl(sock.fileno(), 0x8915, request)[20:24])
            except OSError:
                continue
            if not ipaddress.IPv4Address(addr).is_loopback:
                addresses.append(addr)
    return addresses


def listening_ports(proc: str = "/proc/net") -> dict[str, list[int]]:
    """TCP ports in LISTEN state and bound UDP ports on the host, IPv4 and IPv6."""
    found: dict[str, set[int]] = {"tcp": set(), "udp": set()}
    for proto in ("tcp", "udp"):
        for suffix in ("", "6"):
            try:
                with open(f"{proc}/{proto}{suffix}", encoding="ascii") as table:
                    next(table, None)
                    for line in table:
                        fields = line.split()
                        if len(fields) < 4:
                            continue
                        if proto == "tcp" and fields[3] != "0A":  # LISTEN
                            continue
                        found[proto].add(int(fields[1].rsplit(":", 1)[1], 16))
            except OSError:
                continue
    return {k: sorted(v) for k, v in found.items()}


def interface_names() -> set[str]:
    return {name for _i, name in socket.if_nameindex()}


# libvirt side


def _config_xml(net: libvirt.virNetwork) -> str:
    """Persistent definition, falling back to the live XML where unsupported."""
    try:
        return net.XMLDesc(libvirt.VIR_NETWORK_XML_INACTIVE)
    except libvirt.libvirtError:
        return net.XMLDesc(0)


def _domain_usage(c: libvirt.virConnect) -> dict[str, set[str]]:
    """Network name -> names of the VMs whose config or live XML uses it."""
    usage: dict[str, set[str]] = {}
    for dom in c.listAllDomains():
        xmls = {dom.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE)}
        if dom.isActive():
            xmls.add(dom.XMLDesc(0))
        for xml in xmls:
            root = etree.fromstring(xml.encode(), parser=_PARSER)
            for src in root.iterfind("devices/interface[@type='network']/source"):
                if net := src.get("network"):
                    usage.setdefault(net, set()).add(dom.name())
    return usage


def _running_users(c: libvirt.virConnect, network: str) -> list[str]:
    names = []
    for dom in c.listAllDomains(libvirt.VIR_CONNECT_LIST_DOMAINS_ACTIVE):
        root = etree.fromstring(dom.XMLDesc(0).encode(), parser=_PARSER)
        sources = root.iterfind("devices/interface[@type='network']/source")
        if any(s.get("network") == network for s in sources):
            names.append(dom.name())
    return sorted(names)


def list_networks(conn: LibvirtConnection) -> list[NetworkInfo]:
    def op(c: libvirt.virConnect) -> list[NetworkInfo]:
        usage = _domain_usage(c)
        result = []
        for net in c.listAllNetworks():
            xml = net.XMLDesc(0)
            uuid, kind, mode, bridge, iface, dhcp = parse(xml)
            gateway, gateway_ip = parse_gateway(xml)
            result.append(
                NetworkInfo(
                    name=net.name(),
                    uuid=uuid,
                    kind=kind,
                    forward_mode=mode,
                    bridge=bridge,
                    active=bool(net.isActive()),
                    autostart=bool(net.autostart()),
                    persistent=bool(net.isPersistent()),
                    subnet=str(iface.network) if iface else None,
                    host_ip=str(iface.ip) if iface else None,
                    dhcp=dhcp,
                    used_by=tuple(sorted(usage.get(net.name(), ()))),
                    gateway=gateway,
                    gateway_ip=gateway_ip,
                    interface=bridged_card(xml) if kind == "bridged" else None,
                    vlans=has_vlans_xml(xml),
                )
            )
        return sorted(result, key=lambda n: n.name.casefold())

    return conn.run(op)


def _check_overlap(
    conn: LibvirtConnection,
    subnet: ipaddress.IPv4Network | None,
    ignore: str | None,
    host: Iterable[tuple[str, ipaddress.IPv4Network]],
) -> None:
    if subnet is None:
        return
    networks = list_networks(conn)
    bridges = {n.bridge for n in networks}
    for net in networks:
        if net.name != ignore and net.subnet and subnet.overlaps(ipaddress.IPv4Network(net.subnet)):
            raise Conflict("net.overlap", f"{subnet} overlaps {net.name} ({net.subnet})")
    for iface, network in host:
        if iface not in bridges and subnet.overlaps(network):
            raise Conflict("net.overlap", f"{subnet} overlaps {iface} ({network})")


def free_subnet(
    conn: LibvirtConnection,
    host: Iterable[tuple[str, ipaddress.IPv4Network]],
    start: int = 101,
) -> ipaddress.IPv4Network:
    """First 192.168.X.0/24 from X=start that overlaps nothing."""
    host = list(host)
    taken = [ipaddress.IPv4Network(n.subnet) for n in list_networks(conn) if n.subnet]
    taken += [network for _name, network in host]
    for third in [*range(start, 255), *range(1, start)]:
        candidate = ipaddress.IPv4Network(f"192.168.{third}.0/24")
        if not any(candidate.overlaps(t) for t in taken):
            return candidate
    raise Conflict("net.no_free_subnet", "No free 192.168.x.0/24 subnet")


def free_number(conn: LibvirtConnection) -> int:
    used = {n.bridge for n in list_networks(conn)} | interface_names()
    for number in range(1, MAX_NUMBER + 1):
        if number not in RESERVED_NUMBERS and f"{BRIDGE_PREFIX}{number}" not in used:
            return number
    raise Conflict("net.no_free_number", "Every kvmnet number is taken")


def create_network(
    conn: LibvirtConnection,
    name: str,
    number: int,
    spec: NetworkSpec,
    *,
    autostart: bool = True,
    host: Iterable[tuple[str, ipaddress.IPv4Network]] | None = None,
) -> str:
    if not NAME_RE.match(name):
        raise Invalid("net.bad_name", f"invalid network name: {name}")
    if number in RESERVED_NUMBERS or not (0 < number <= MAX_NUMBER):
        raise Invalid("net.bad_number", f"kvmnet{number} cannot be used")
    spec = fit_range(spec)
    check_spec(spec)
    bridge = f"{BRIDGE_PREFIX}{number}"
    networks = list_networks(conn)
    if any(n.name == name for n in networks):
        raise Conflict("net.exists", f"{name} already exists")
    if any(n.bridge == bridge for n in networks) or bridge in interface_names():
        raise Conflict("net.bridge_taken", f"{bridge} is already used")
    _check_overlap(conn, spec.subnet, None, host_subnets() if host is None else host)

    xml = apply_spec(None, name, bridge, spec)

    def op(c: libvirt.virConnect) -> None:
        check_vlans(c, spec.vlans)
        net = c.networkDefineXML(xml)
        net.setAutostart(int(autostart))
        net.create()

    conn.run(op)
    return name


def _needs_restart(xml: str, spec: NetworkSpec) -> bool:
    """Only the DHCP range changes on a running network."""
    _uuid, kind, _mode, _bridge, iface, dhcp = parse(xml)
    gateway, gateway_ip = parse_gateway(xml)
    host = spec.host_address() if spec.host_adapter else None
    same_address = (iface is None and host is None) or (
        iface is not None and host is not None and iface.network == spec.subnet and iface.ip == host
    )
    mode = spec.gateway_mode
    wanted_gateway = (mode, spec.gateway_ip if mode == "custom" else None)
    return not (
        kind == spec.kind
        and has_vlans_xml(xml) == spec.vlans
        and same_address
        and (dhcp is None) == (spec.dhcp is None)
        and (gateway, gateway_ip) == wanted_gateway
    )


def _prepare(
    conn: LibvirtConnection,
    name: str,
    spec: NetworkSpec,
    host: Iterable[tuple[str, ipaddress.IPv4Network]] | None,
) -> tuple[NetworkSpec, str, str, bool, bool]:
    """(fitted spec, current xml, new xml, active, restart needed), all checked."""
    spec = fit_range(spec)
    check_spec(spec)

    def current(c: libvirt.virConnect) -> tuple[str, bool]:
        check_vlans(c, spec.vlans)
        net = c.networkLookupByName(name)
        return _config_xml(net), bool(net.isActive())

    xml, active = conn.run(current)
    _uuid, kind, _mode, bridge, _iface, _dhcp = parse(xml)
    if kind in ("other", "bridged"):
        raise Conflict("net.not_editable", f"{name} is not a host-only or NAT network")
    _check_overlap(conn, spec.subnet, name, host_subnets() if host is None else host)
    return spec, xml, apply_spec(xml, name, bridge or name, spec), active, _needs_restart(xml, spec)


def plan_update(
    conn: LibvirtConnection,
    name: str,
    spec: NetworkSpec,
    *,
    host: Iterable[tuple[str, ipaddress.IPv4Network]] | None = None,
) -> UpdatePlan:
    _spec, _xml, _new, active, restart = _prepare(conn, name, spec, host)
    running = conn.run(lambda c: _running_users(c, name)) if active and restart else []
    return UpdatePlan(restart=restart, running=tuple(running))


def _stop(conn: LibvirtConnection, names: list[str], how: str) -> None:
    """Shut down (or power off) these VMs and wait for them; 409 if some still run."""

    def order(c: libvirt.virConnect) -> None:
        for vm in names:
            dom = c.lookupByName(vm)
            if not dom.isActive():
                continue
            if how == "poweroff":
                dom.destroy()
            else:
                dom.shutdownFlags(0)

    conn.run(order)
    for _ in range(SHUTDOWN_WAIT_S):
        still = conn.run(lambda c: [n for n in names if c.lookupByName(n).isActive()])
        if not still:
            return
        time.sleep(1)
    raise Conflict("net.vms_still_running", "Still running after shutdown: " + ", ".join(still))


def update_network(
    conn: LibvirtConnection,
    name: str,
    spec: NetworkSpec,
    *,
    host: Iterable[tuple[str, ipaddress.IPv4Network]] | None = None,
    stop_vms: Literal["shutdown", "poweroff"] | None = None,
) -> None:
    """Change a network. When it must restart while VMs use it, they are stopped
    first (only when asked: stop_vms), then started again."""
    spec, xml, new_xml, active, restart = _prepare(conn, name, spec, host)
    _uuid, _kind, _mode, _bridge, _iface, dhcp = parse(xml)
    running = conn.run(lambda c: _running_users(c, name)) if active and restart else []
    if running and stop_vms is None:
        raise Conflict("net.in_use", "Power off the VMs using it first: " + ", ".join(running))
    if running:
        _stop(conn, running, stop_vms or "shutdown")

    def op(c: libvirt.virConnect) -> None:
        c.networkDefineXML(new_xml)
        if not active:
            return
        net = c.networkLookupByName(name)
        if restart:
            net.destroy()
            net.create()
            return
        if spec.dhcp is not None and dhcp is not None and dhcp != spec.dhcp:
            old = etree.Element("range", start=dhcp.start, end=dhcp.end)
            section = etree.Element("range", start=spec.dhcp.start, end=spec.dhcp.end)
            net.update(
                libvirt.VIR_NETWORK_UPDATE_COMMAND_DELETE,
                libvirt.VIR_NETWORK_SECTION_IP_DHCP_RANGE,
                -1,
                etree.tostring(old).decode(),
                libvirt.VIR_NETWORK_UPDATE_AFFECT_LIVE,
            )
            net.update(
                libvirt.VIR_NETWORK_UPDATE_COMMAND_ADD_LAST,
                libvirt.VIR_NETWORK_SECTION_IP_DHCP_RANGE,
                -1,
                etree.tostring(section).decode(),
                libvirt.VIR_NETWORK_UPDATE_AFFECT_LIVE,
            )

    conn.run(op)

    def restart_vms(c: libvirt.virConnect) -> None:
        for vm in running:
            dom = c.lookupByName(vm)
            if not dom.isActive():
                dom.create()

    if running:
        conn.run(restart_vms)


def set_bridged(
    conn: LibvirtConnection, name: str, card: str, *, cards: list[HostCard] | None = None
) -> None:
    """Make the bridged network, or have it join another card."""
    if not NAME_RE.match(name):
        raise Invalid("net.bad_name", f"invalid network name: {name}")
    check_card(card, host_cards() if cards is None else cards)

    def op(c: libvirt.virConnect) -> None:
        existing = next((n for n in c.listAllNetworks() if n.name() == name), None)
        if existing is None:
            net = c.networkDefineXML(bridged_xml(name, card))
            net.setAutostart(1)
            net.create()
            return
        uuid, kind, *_rest = parse(existing.XMLDesc(0))
        if kind != "bridged":
            raise Conflict("net.exists", f"{name} already exists")
        if running := _running_users(c, name):
            raise Conflict("net.in_use", "Power off the VMs using it first: " + ", ".join(running))
        if active := existing.isActive():
            existing.destroy()
        net = c.networkDefineXML(bridged_xml(name, card, uuid))
        if active:
            net.create()

    conn.run(op)


def rename_network(conn: LibvirtConnection, name: str, new_name: str) -> None:
    if not NAME_RE.match(new_name):
        raise Invalid("net.bad_name", f"invalid network name: {new_name}")

    def op(c: libvirt.virConnect) -> None:
        if new_name in {n.name() for n in c.listAllNetworks()}:
            raise Conflict("net.exists", f"{new_name} already exists")
        if running := _running_users(c, name):
            raise Conflict("net.in_use", "Running VMs use it: " + ", ".join(running))
        former = _config_xml(c.networkLookupByName(name))
        root = etree.fromstring(former.encode(), parser=_PARSER)
        root.find("name").text = new_name  # type: ignore[union-attr]
        for uuid in root.findall("uuid"):
            root.remove(uuid)
        followers = _references(c, name, new_name)
        _replace_network(c, name, former, etree.tostring(root).decode())
        done: list[_Reference] = []
        try:
            for reference in followers:
                reference.write(reference.new)
                done.append(reference)
        except libvirt.libvirtError:
            # The network and everything that names it, or nothing.
            for reference in reversed(done):
                with contextlib.suppress(libvirt.libvirtError):
                    reference.write(reference.former)
            _replace_network(c, new_name, former, former)
            raise

    conn.run(op)


@dataclass(frozen=True, slots=True)
class _Reference:
    """A definition that names a network, and how libvirt takes it back."""

    write: Callable[[str], object]
    former: str
    new: str


def _references(c: libvirt.virConnect, name: str, new_name: str) -> list[_Reference]:
    """Where VMs name the network: their definition, their snapshots, their saved state."""
    found: list[_Reference] = []

    def add(write: Callable[[str], object], xml: str) -> None:
        root = etree.fromstring(xml.encode(), parser=_PARSER)
        cards = [
            source
            for source in root.iterfind(".//interface[@type='network']/source")
            if source.get("network") == name
        ]
        for source in cards:
            source.set("network", new_name)
        if cards:
            found.append(_Reference(write, xml, etree.tostring(root).decode()))

    for dom in c.listAllDomains(libvirt.VIR_CONNECT_LIST_DOMAINS_PERSISTENT):
        add(
            c.defineXML,
            dom.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE | libvirt.VIR_DOMAIN_XML_SECURE),
        )
        for snapshot in dom.listAllSnapshots(0):
            flags = libvirt.VIR_DOMAIN_SNAPSHOT_CREATE_REDEFINE
            if snapshot.isCurrent(0):
                flags |= libvirt.VIR_DOMAIN_SNAPSHOT_CREATE_CURRENT
            add(
                partial(dom.snapshotCreateXML, flags=flags),
                snapshot.getXMLDesc(libvirt.VIR_DOMAIN_SNAPSHOT_XML_SECURE),
            )
        if dom.hasManagedSaveImage(0):
            add(
                dom.managedSaveDefineXML,
                dom.managedSaveGetXMLDesc(libvirt.VIR_DOMAIN_SAVE_IMAGE_XML_SECURE),
            )
    return found


def _replace_network(c: libvirt.virConnect, name: str, former: str, xml: str) -> None:
    """Another definition instead of this network, in the same state; former is put back
    when libvirt refuses."""
    net = c.networkLookupByName(name)
    active, autostart = bool(net.isActive()), bool(net.autostart())

    def make(definition: str) -> None:
        made = c.networkDefineXML(definition)
        try:
            made.setAutostart(int(autostart))
            if active:
                made.create()
        except libvirt.libvirtError:
            made.undefine()
            raise

    if active:
        net.destroy()
    net.undefine()
    try:
        make(xml)
    except libvirt.libvirtError:
        make(former)
        raise


def delete_network(conn: LibvirtConnection, name: str) -> None:
    def op(c: libvirt.virConnect) -> None:
        if users := sorted(_domain_usage(c).get(name, ())):
            raise Conflict("net.in_use", "Used by: " + ", ".join(users))
        net = c.networkLookupByName(name)
        if net.isActive():
            net.destroy()
        if net.isPersistent():
            net.undefine()

    conn.run(op)


def _reservations(xml: str) -> dict[str, tuple[Reservation, str]]:
    """By card: the reservation, and the element libvirt knows it by."""
    root = etree.fromstring(xml.encode(), parser=_PARSER)
    ip = _ipv4_element(root)
    found = {}
    for host in ip.iterfind("dhcp/host") if ip is not None else ():
        mac, address = host.get("mac", "").lower(), host.get("ip")
        if mac and address:
            element = etree.tostring(host, with_tail=False).decode()
            found[mac] = Reservation(mac, address, host.get("name", "")), element
    return found


def reservations(conn: LibvirtConnection, name: str) -> list[Reservation]:
    xml = conn.run(lambda c: _config_xml(c.networkLookupByName(name)))
    rows = [found for found, _element in _reservations(xml).values()]
    return sorted(rows, key=lambda r: ipaddress.IPv4Address(r.ip))


def set_reservations(conn: LibvirtConnection, name: str, wanted: list[Reservation]) -> None:
    def op(c: libvirt.virConnect) -> None:
        net = c.networkLookupByName(name)
        xml = _config_xml(net)
        _uuid, _kind, _mode, _bridge, iface, dhcp = parse(xml)
        host = str(iface.ip) if iface and dhcp else None
        check_reservations(wanted, str(iface.network) if iface else None, host)
        new = {r.mac.lower(): Reservation(r.mac.lower(), r.ip, r.name) for r in wanted}
        old = _reservations(xml)
        gone = [e for mac, (r, e) in old.items() if new.get(mac) != r]
        added = [r for mac, r in new.items() if mac not in old or old[mac][0] != r]
        flags = libvirt.VIR_NETWORK_UPDATE_AFFECT_CONFIG
        if net.isActive():
            flags |= libvirt.VIR_NETWORK_UPDATE_AFFECT_LIVE
        section = libvirt.VIR_NETWORK_SECTION_IP_DHCP_HOST
        for element in gone:
            net.update(libvirt.VIR_NETWORK_UPDATE_COMMAND_DELETE, section, -1, element, flags)
        for item in added:
            node = etree.Element("host", mac=item.mac, ip=item.ip)
            if item.name:
                node.set("name", item.name)
            text = etree.tostring(node).decode()
            net.update(libvirt.VIR_NETWORK_UPDATE_COMMAND_ADD_LAST, section, -1, text, flags)

    conn.run(op)


def set_state(
    conn: LibvirtConnection, name: str, *, active: bool | None, autostart: bool | None
) -> None:
    def op(c: libvirt.virConnect) -> None:
        net = c.networkLookupByName(name)
        if autostart is not None:
            net.setAutostart(int(autostart))
        if active is True and not net.isActive():
            net.create()
        elif active is False and net.isActive():
            net.destroy()

    conn.run(op)


def add_bridged_default(conn: LibvirtConnection) -> list[str]:
    """The bridged network where there is none and a wired card to join."""
    wanted = bridged_default(list_networks(conn), host_cards())
    if wanted.exists or wanted.card is None:
        return []
    set_bridged(conn, wanted.name, wanted.card)
    return [wanted.name]


def restore_defaults(
    conn: LibvirtConnection, host: Iterable[tuple[str, ipaddress.IPv4Network]] | None = None
) -> list[str]:
    """Create the usual networks if missing, or reset their settings; returns names touched.

    A bridged network that is there keeps its card.
    """
    host = list(host_subnets() if host is None else host)
    touched = []
    for name, (kind, number) in DEFAULTS.items():
        existing = next((n for n in list_networks(conn) if n.name == name), None)
        if existing is not None and existing.subnet:
            subnet = ipaddress.IPv4Network(existing.subnet)
        else:
            subnet = free_subnet(conn, host, DEFAULT_SUBNET_STARTS[name])
        spec = NetworkSpec(kind, subnet, True, default_dhcp(subnet))
        if existing is None:
            create_network(conn, name, number, spec, host=host)
        elif existing.kind in DEFAULT_KINDS:
            update_network(conn, name, spec, host=host)
        else:
            continue
        touched.append(name)
    return [*add_bridged_default(conn), *touched]
