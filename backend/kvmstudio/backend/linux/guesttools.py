"""Install the guest tools from a small CD made by KVM Studio (F-64).

The CD goes into a CD/DVD drive of the VM; the user starts the installer in
the guest. Nothing depends on the guest keyboard layout.

- Linux: install.sh installs qemu-guest-agent and spice-vdagent with the
  package manager it finds.
- Windows: autorun.inf, Install-Tools.bat and virtio-win-guest-tools.exe
  (drivers, qemu-guest-agent, spice-vdagent), copied from the virtio-win ISO
  of the Preferences, which is only read. One drive is enough: a running VM
  cannot get a new SATA drive before it is powered off.

The CD lives in <location>/KVM-Studio/Tools, KVM Studio's own folder that QEMU
can already reach, never in a user ISO library. What the drives held before is
written in the VM <metadata> and put back on eject.
"""

from __future__ import annotations

import json
from typing import Any

import libvirt
from lxml import etree

from ...config import Config
from ...errors import ApiException
from ..common.tools_cd import LINUX_COMMAND, build_iso, checked_virtio_iso, tools_dir, virtio_iso
from ..errors import Conflict
from ..types import GuestFamily as Family
from ..types import GuestToolsState
from . import hardware
from .connection import LibvirtConnection
from .errors import facet
from .metadata import metadata_values, set_metadata

LIBOSINFO_NS = "http://libosinfo.org/xmlns/libvirt/domain/1.0"
AGENT_CHANNEL = "org.qemu.guest_agent.0"
AGENT_TIMEOUT = 30
NO_AGENT = (
    libvirt.VIR_ERR_AGENT_UNRESPONSIVE,
    libvirt.VIR_ERR_ARGUMENT_UNSUPPORTED,  # no channel for it
    libvirt.VIR_ERR_OPERATION_INVALID,  # powered off
)
_PARSER = etree.XMLParser(resolve_entities=False)


def guess_family(xml: str) -> Family | None:
    """From our profile, or from the libosinfo id virt-manager records."""
    profile = metadata_values(xml).get("profile", "")
    if profile.startswith("windows"):
        return "windows"
    if profile in ("linux", "nested"):
        return "linux"
    if profile == "firewall":
        return "bsd"
    root = etree.fromstring(xml.encode(), parser=_PARSER)
    os_el = root.find(f"metadata/{{{LIBOSINFO_NS}}}libosinfo/{{{LIBOSINFO_NS}}}os")
    os_id = os_el.get("id", "") if os_el is not None else ""
    if "microsoft.com/win" in os_id:
        return "windows"
    if "freebsd" in os_id or "opnsense" in os_id or "pfsense" in os_id:
        return "bsd"
    if any(
        name in os_id
        for name in ("debian", "ubuntu", "fedoraproject", "redhat", "centos", "rocky", "alma",
                     "suse", "archlinux", "linux")
    ):  # fmt: skip
        return "linux"
    return None


def agent_responds(dom: libvirt.virDomain) -> bool:
    import libvirt_qemu

    try:
        answer = libvirt_qemu.qemuAgentCommand(dom, json.dumps({"execute": "guest-ping"}), 3, 0)
    except libvirt.libvirtError:
        return False
    return "return" in json.loads(answer or "{}")


def has_agent_channel(xml: str) -> bool:
    root = etree.fromstring(xml.encode(), parser=_PARSER)
    return root.find(f"devices/channel/target[@name='{AGENT_CHANNEL}']") is not None


def _cdroms(xml: str) -> list[tuple[str, str | None]]:
    root = etree.fromstring(xml.encode(), parser=_PARSER)
    drives = []
    for disk in root.iterfind("devices/disk[@device='cdrom']"):
        target = disk.find("target")
        source = disk.find("source")
        if target is not None and target.get("dev"):
            drives.append(
                (target.get("dev", ""), source.get("file") if source is not None else None)
            )
    return drives


def _xml(conn: LibvirtConnection, uuid: str) -> tuple[str, bool]:
    def op(c: libvirt.virConnect) -> tuple[str, bool]:
        dom = c.lookupByUUIDString(uuid)
        return dom.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE), bool(dom.isActive())

    return conn.run(op)


def _add_agent_channel(conn: LibvirtConnection, uuid: str) -> None:
    def op(c: libvirt.virConnect) -> None:
        dom = c.lookupByUUIDString(uuid)
        root = etree.fromstring(
            dom.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE).encode(), parser=_PARSER
        )
        devices = root.find("devices")
        if devices is None:
            return
        channel = etree.SubElement(devices, "channel", type="unix")
        etree.SubElement(channel, "target", type="virtio", name=AGENT_CHANNEL)
        c.defineXML(etree.tostring(root).decode())

    conn.run(op)


def _saved(xml: str) -> dict[str, str]:
    try:
        value = json.loads(metadata_values(xml).get("tools_media", "") or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def inserted(xml: str) -> bool:
    return bool(_saved(xml))


def insert(conn: LibvirtConnection, config: Config, uuid: str, family: Family) -> tuple[str, bool]:
    """Put the tools CD in one drive; returns the drive and whether a power cycle is due.

    The drive is one that already holds the CD, else an empty one, else one
    holding something else (put back at eject). On a running VM a drive that
    is only in the config comes last, and a drive is added only when there is
    none: SATA drives appear after the VM is powered off and started again.
    """
    if family not in ("windows", "linux"):
        raise ApiException(422, "guest.unsupported", f"no guest tools for {family} guests")
    virtio = checked_virtio_iso(config) if family == "windows" else None
    cd = build_iso(family, tools_dir(config) / f"kvmstudio-tools-{family}.iso", virtio)

    xml, active = _xml(conn, uuid)
    live = None
    if active:
        live_xml = conn.run(lambda c: c.lookupByUUIDString(uuid).XMLDesc(0))
        live = {target for target, _path in _cdroms(live_xml)}
    restart = False
    if not has_agent_channel(xml):
        _add_agent_channel(conn, uuid)
        restart = active
    saved = _saved(xml)
    drives = _cdroms(xml)
    drives.sort(
        key=lambda d: (live is not None and d[0] not in live, d[0] not in saved, d[1] is not None)
    )
    if drives:
        target, previous = drives[0]
        restart = restart or (live is not None and target not in live)
    else:
        target, added_live = hardware.add_cdrom_drive(conn, uuid, None)
        previous = None
        restart = restart or added_live
    if target not in saved:
        saved[target] = previous or ""
    hardware.set_media(conn, uuid, target, str(cd))
    conn.run(
        lambda c: set_metadata(
            c.lookupByUUIDString(uuid), tools_media=json.dumps(saved), family=family
        )
    )
    return target, restart


def eject(conn: LibvirtConnection, uuid: str) -> list[str]:
    """Put back what the drives held before; returns the drives touched."""
    xml, _active = _xml(conn, uuid)
    saved = _saved(xml)
    present = {target for target, _path in _cdroms(xml)}
    for target, path in saved.items():
        if target in present:
            hardware.set_media(conn, uuid, target, path or None)
    conn.run(lambda c: set_metadata(c.lookupByUUIDString(uuid), tools_media=""))
    return sorted(t for t in saved if t in present)


@facet
class GuestTools:
    def __init__(self, conn: LibvirtConnection) -> None:
        self._conn = conn

    def state(self, config: Config, uuid: str) -> GuestToolsState:
        """Its system, whether its agent answers, whether the tools CD is in."""

        def op(c: libvirt.virConnect) -> GuestToolsState:
            dom = c.lookupByUUIDString(uuid)
            active = bool(dom.isActive())
            xml = dom.XMLDesc(0)
            family = metadata_values(xml).get("family") or guess_family(xml)
            state, iso = virtio_iso(config)
            return GuestToolsState(
                active=active,
                family=family if family in ("windows", "linux", "bsd", "other") else None,  # type: ignore[arg-type]
                agent=active and agent_responds(dom),
                inserted=inserted(xml),
                virtio_win=str(iso) if iso else None,
                virtio_state=state,
                linux_command=LINUX_COMMAND,
            )

        return self._conn.run(op)

    def insert(self, config: Config, uuid: str, family: Family) -> tuple[str, bool]:
        """Put the tools CD in; the drive and whether it waits for a restart."""
        return insert(self._conn, config, uuid, family)

    def eject(self, uuid: str) -> list[str]:
        """Take the tools CD out, putting back what was there; the drives."""
        return eject(self._conn, uuid)

    def agent_responds(self, uuid: str) -> bool:
        def op(c: libvirt.virConnect) -> bool:
            dom = c.lookupByUUIDString(uuid)
            return bool(dom.isActive()) and agent_responds(dom)

        return self._conn.run(op)

    def ask_agent(self, uuid: str, command: str, arguments: dict[str, Any]) -> Any:
        import libvirt_qemu

        text = json.dumps({"execute": command, "arguments": arguments})

        def op(c: libvirt.virConnect) -> str:
            dom = c.lookupByUUIDString(uuid)
            try:
                return str(libvirt_qemu.qemuAgentCommand(dom, text, AGENT_TIMEOUT, 0))
            except libvirt.libvirtError as exc:
                if exc.get_error_code() in NO_AGENT:
                    raise Conflict("guest.no_agent", str(exc)) from exc
                raise Conflict("guest.refused", str(exc)) from exc

        return json.loads(self._conn.run(op)).get("return")
