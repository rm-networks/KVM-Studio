"""Displays of a domain (VNC, SPICE), its copy and paste channel and whether it
has a serial console, read from and written to its XML."""

from __future__ import annotations

import libvirt
from lxml import etree

from ..types import DisplayState
from .connection import LibvirtConnection
from .console import graphics_types, has_serial
from .errors import facet
from .xml.devices import use_qemu_vdagent, vnc_graphics

_PARSER = etree.XMLParser(resolve_entities=False)


def _isolated(xml: str) -> bool:
    """Copy and paste turned off in Options > Isolation (channel kept, copypaste='no')."""
    root = etree.fromstring(xml.encode(), parser=_PARSER)
    clips = root.findall("devices/channel[@type='qemu-vdagent']/source/clipboard")
    return bool(clips) and all(c.get("copypaste") == "no" for c in clips)


def _has_vdagent(xml: str) -> bool:
    root = etree.fromstring(xml.encode(), parser=_PARSER)
    for channel in root.iterfind("devices/channel[@type='qemu-vdagent']"):
        clip = channel.find("source/clipboard")
        if clip is not None and clip.get("copypaste") == "yes":
            return True
    return False


def _edit_devices(conn: libvirt.virConnect, uuid: str, vnc: bool) -> bool:
    dom = conn.lookupByUUIDString(uuid)
    root = etree.fromstring(
        dom.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE).encode(),
        parser=etree.XMLParser(resolve_entities=False),
    )
    devices = root.find("devices")
    if devices is not None:
        changed = use_qemu_vdagent(devices)
        if vnc and devices.find("graphics[@type='vnc']") is None:
            devices.append(vnc_graphics())
            changed = True
        if changed:
            conn.defineXML(etree.tostring(root).decode())
    # Graphics and channels are not hot-plugged: a running VM gets them at next boot.
    return bool(dom.isActive())


@facet
class Display:
    def __init__(self, conn: LibvirtConnection) -> None:
        self._conn = conn

    def info(self, uuid: str) -> DisplayState:
        """The displays and the copy and paste channel of a VM, now and at next start."""

        def op(c: libvirt.virConnect) -> DisplayState:
            dom = c.lookupByUUIDString(uuid)
            active = bool(dom.isActive())
            live = dom.XMLDesc(0)
            config = dom.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE) if dom.isPersistent() else live
            return DisplayState(
                live=graphics_types(live) if active else [],
                config=graphics_types(config),
                clipboard=_has_vdagent(live if active else config),
                clipboard_config=_has_vdagent(config),
                clipboard_isolated=_isolated(config),
                active=active,
                serial=has_serial(live if active else config),
            )

        return self._conn.run(op)

    def enable_console(self, uuid: str) -> bool:
        """A VNC display and the copy and paste channel; True when it waits for a restart."""
        return self._conn.run(lambda c: _edit_devices(c, uuid, vnc=True))
