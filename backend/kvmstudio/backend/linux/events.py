"""Domain events of libvirt, reported to the core as VmEvents.

libvirt calls back from its event-loop thread; the subscribers are told
right there, from that thread. The callbacks are registered on every new
connection (a dropped one is reopened), from the first subscriber on.
"""

from __future__ import annotations

import contextlib
import threading
from typing import Any

import libvirt

from ..events import EventSink, VmEvent
from .connection import LibvirtConnection
from .errors import facet


class _Source:
    """The libvirt side: callbacks registered on each connection."""

    def __init__(self, conn: LibvirtConnection) -> None:
        self._conn = conn
        self._sinks: list[EventSink] = []
        self._lock = threading.Lock()
        self._hooked = False
        self._registrations: list[tuple[libvirt.virConnect, int]] = []

    def subscribe(self, sink: EventSink) -> None:
        with self._lock:
            self._sinks.append(sink)
            hook = not self._hooked
            self._hooked = True
        if hook:
            self._conn.add_connect_hook(self._register)

    def unsubscribe(self, sink: EventSink) -> None:
        with self._lock:
            with contextlib.suppress(ValueError):
                self._sinks.remove(sink)
            if self._sinks:
                return
            registrations, self._registrations = self._registrations, []
        for conn, callback_id in registrations:
            with contextlib.suppress(libvirt.libvirtError):
                conn.domainEventDeregisterAny(callback_id)

    def _tell(self, event: VmEvent) -> None:
        for sink in list(self._sinks):
            sink.vm_event(event)

    # Runs in whichever thread opens the connection.
    def _register(self, conn: libvirt.virConnect) -> None:
        callback_id = conn.domainEventRegisterAny(
            None, libvirt.VIR_DOMAIN_EVENT_ID_LIFECYCLE, self._on_lifecycle, None
        )
        self._registrations.append((conn, callback_id))
        callback_id = conn.domainEventRegisterAny(
            None, libvirt.VIR_DOMAIN_EVENT_ID_REBOOT, self._on_reboot, None
        )
        self._registrations.append((conn, callback_id))
        with contextlib.suppress(libvirt.libvirtError):
            conn.registerCloseCallback(self._on_close, None)

    # Run in the libvirt event-loop thread.
    def _on_lifecycle(
        self, _conn: libvirt.virConnect, dom: libvirt.virDomain, event: int, detail: int, _o: Any
    ) -> None:
        # A rename is "undefined" under the old name, then "defined" under the new
        # one: the VM never goes away, the second event carries its new name.
        if event == libvirt.VIR_DOMAIN_EVENT_UNDEFINED and (
            detail == libvirt.VIR_DOMAIN_EVENT_UNDEFINED_RENAMED
        ):
            return
        removed = event == libvirt.VIR_DOMAIN_EVENT_UNDEFINED
        self._tell(VmEvent(dom.UUIDString(), "removed" if removed else "changed"))

    def _on_reboot(self, _conn: libvirt.virConnect, dom: libvirt.virDomain, _o: Any) -> None:
        self._tell(VmEvent(dom.UUIDString(), "rebooted"))

    def _on_close(self, _conn: libvirt.virConnect, _reason: int, _opaque: Any) -> None:
        for sink in list(self._sinks):
            sink.connection_lost()


@facet
class Events:
    def __init__(self, conn: LibvirtConnection) -> None:
        self._conn = conn
        self._source = _Source(conn)

    def subscribe(self, sink: EventSink) -> None:
        """Report every VM event to sink, from libvirt's event thread."""
        self._source.subscribe(sink)

    def unsubscribe(self, sink: EventSink) -> None:
        self._source.unsubscribe(sink)

    def ping(self) -> None:
        """Reach the hypervisor (reopening the connection if needed); fails if it is away."""
        self._conn.run(lambda c: c.getLibVersion())
