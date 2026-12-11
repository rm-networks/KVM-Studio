"""Access points of the consoles: the VNC display and the serial console of
a domain, opened through libvirt. The core relays them to the browser."""

from __future__ import annotations

import contextlib
import socket
import time
from collections.abc import Callable
from typing import Any

import libvirt
from lxml import etree

from ..errors import Conflict, TimedOut
from ..protocol import SerialChannel
from .connection import LibvirtConnection
from .errors import facet

CHUNK = 65536
# A full stream (guest not reading) is retried this long before giving up.
SEND_TIMEOUT = 5.0


def _connection(given: Any) -> LibvirtConnection:
    """The connection of a Linux backend, or the connection itself."""
    return given if isinstance(given, LibvirtConnection) else given.conn


def graphics_types(xml: str) -> list[str]:
    """Types of the <graphics> devices, in order ("vnc", "spice"...)."""
    root = etree.fromstring(xml.encode(), parser=etree.XMLParser(resolve_entities=False))
    return [g.get("type", "") for g in root.iterfind("devices/graphics")]


def open_vnc_socket(conn: Any, uuid: str) -> socket.socket:
    """A socket to the VNC display of a running VM (conn: a connection or a Linux backend)."""
    connection = _connection(conn)

    def op(c: libvirt.virConnect) -> int:
        dom = c.lookupByUUIDString(uuid)
        # VMs made in virt-manager often have SPICE first: pick the VNC display.
        types = graphics_types(dom.XMLDesc(0))
        if "vnc" not in types:
            raise Conflict("console.no_vnc", "The virtual machine has no VNC display")
        return dom.openGraphicsFD(types.index("vnc"), libvirt.VIR_DOMAIN_OPEN_GRAPHICS_SKIPAUTH)

    return socket.socket(fileno=connection.run(op))


def has_serial(xml: str) -> bool:
    root = etree.fromstring(xml.encode(), parser=etree.XMLParser(resolve_entities=False))
    return root.find("devices/console") is not None or root.find("devices/serial") is not None


class LibvirtSerial:
    def __init__(self, stream: libvirt.virStream) -> None:
        self._stream = stream
        self._closed = False

    def start(self, on_data: Callable[[bytes], None], on_end: Callable[[], None]) -> None:
        def readable(stream: libvirt.virStream, events: int, _opaque: object) -> None:
            if events & (libvirt.VIR_STREAM_EVENT_ERROR | libvirt.VIR_STREAM_EVENT_HANGUP):
                on_end()
                return
            try:
                while True:
                    data = stream.recv(CHUNK)
                    if isinstance(data, int):  # -2: nothing more for now
                        return
                    if not data:  # end of stream
                        on_end()
                        return
                    on_data(data)
            except libvirt.libvirtError:
                on_end()

        mask = (
            libvirt.VIR_STREAM_EVENT_READABLE
            | libvirt.VIR_STREAM_EVENT_ERROR
            | libvirt.VIR_STREAM_EVENT_HANGUP
        )
        self._stream.eventAddCallback(mask, readable, None)

    def send(self, data: bytes) -> None:
        deadline = time.monotonic() + SEND_TIMEOUT
        while data:
            sent = self._stream.send(data)
            if sent == -2:
                if time.monotonic() > deadline:
                    raise TimedOut("serial.stalled", "The serial console does not read")
                time.sleep(0.01)
                continue
            data = data[sent:]

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        with contextlib.suppress(libvirt.libvirtError):
            self._stream.eventRemoveCallback()
        with contextlib.suppress(libvirt.libvirtError):
            self._stream.abort()


def open_libvirt_serial(conn: Any, uuid: str) -> SerialChannel:
    """The serial console stream of a VM (conn: a connection or a Linux backend)."""
    connection = _connection(conn)

    def op(c: libvirt.virConnect) -> SerialChannel:
        dom = c.lookupByUUIDString(uuid)
        if not has_serial(dom.XMLDesc(0)):
            raise Conflict("serial.none", "The virtual machine has no serial console")
        stream = c.newStream(libvirt.VIR_STREAM_NONBLOCK)
        # Without FORCE: a console already open elsewhere (virsh console) is
        # reported, not taken away.
        dom.openConsole(None, stream, 0)
        return LibvirtSerial(stream)

    return connection.run(op)


@facet
class Console:
    def __init__(self, conn: LibvirtConnection) -> None:
        self._conn = conn

    def open_vnc(self, uuid: str) -> socket.socket:
        """A socket speaking RFB to the VNC display of the running VM."""
        return open_vnc_socket(self._conn, uuid)

    def open_serial(self, uuid: str) -> SerialChannel:
        """The first serial console of the running VM."""
        return open_libvirt_serial(self._conn, uuid)
