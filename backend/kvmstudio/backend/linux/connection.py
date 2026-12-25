"""Shared libvirt connection, reopened automatically when it drops."""

from __future__ import annotations

import contextlib
import threading
import time
from collections.abc import Callable
from typing import TypeVar

import libvirt

from ..types import DomainState, DomainSummary, HostInfo

T = TypeVar("T")

# The first libvirt that puts the cards of a Linux bridge in VLANs.
VLAN_VERSION = 11_000_000


_STATES: dict[int, DomainState] = {
    libvirt.VIR_DOMAIN_NOSTATE: "unknown",
    libvirt.VIR_DOMAIN_RUNNING: "running",
    libvirt.VIR_DOMAIN_BLOCKED: "running",
    libvirt.VIR_DOMAIN_PAUSED: "paused",
    libvirt.VIR_DOMAIN_SHUTDOWN: "shutting_down",
    libvirt.VIR_DOMAIN_SHUTOFF: "shutoff",
    libvirt.VIR_DOMAIN_CRASHED: "crashed",
    libvirt.VIR_DOMAIN_PMSUSPENDED: "suspended",
}

# By default libvirt-python prints every error on stderr, even the ones we handle.
libvirt.registerErrorHandler(lambda _ctx, _err: None, None)

_event_loop_lock = threading.Lock()
_event_loop_started = False


def start_event_loop() -> None:
    """Run libvirt's default event loop in a daemon thread (once per process).

    It delivers domain events and keepalives. It must be registered before the
    first connection is opened, which LibvirtConnection guarantees.
    """
    global _event_loop_started
    with _event_loop_lock:
        if _event_loop_started:
            return
        libvirt.virEventRegisterDefaultImpl()

        def loop() -> None:
            while True:
                try:
                    libvirt.virEventRunDefaultImpl()
                except libvirt.libvirtError:
                    time.sleep(1)  # without this thread nothing is heard of the VMs any more

        threading.Thread(target=loop, name="libvirt-events", daemon=True).start()
        _event_loop_started = True


def format_version(packed: int) -> str:
    """libvirt packs versions as major * 1_000_000 + minor * 1000 + release."""
    return f"{packed // 1_000_000}.{packed // 1000 % 1000}.{packed % 1000}"


def _alive(conn: libvirt.virConnect) -> bool:
    try:
        return conn.isAlive() == 1
    except libvirt.libvirtError:
        return False


ConnectHook = Callable[[libvirt.virConnect], None]


class LibvirtConnection:
    def __init__(self, uri: str) -> None:
        start_event_loop()
        self.uri = uri
        self._conn: libvirt.virConnect | None = None
        self._lock = threading.Lock()
        self._hooks: list[ConnectHook] = []

    def add_connect_hook(self, hook: ConnectHook) -> None:
        """Call hook on every new connection (event registrations live there)."""
        with self._lock:
            self._hooks.append(hook)
            if self._conn is not None:
                hook(self._conn)

    def _get(self) -> libvirt.virConnect:
        with self._lock:
            if self._conn is not None and _alive(self._conn):
                return self._conn
            self._discard()
            conn = libvirt.open(self.uri)
            with contextlib.suppress(libvirt.libvirtError):
                # Detects a dead daemon within ~15 s; unsupported by some drivers.
                conn.setKeepAlive(5, 3)
            for hook in self._hooks:
                hook(conn)
            self._conn = conn
            return conn

    def _discard(self) -> None:
        if self._conn is not None:
            with contextlib.suppress(libvirt.libvirtError):
                self._conn.close()
            self._conn = None

    def close(self) -> None:
        with self._lock:
            self._discard()

    def run(self, op: Callable[[libvirt.virConnect], T]) -> T:
        """Run op on the connection, retrying once if the link died meanwhile."""
        conn = self._get()
        try:
            return op(conn)
        except libvirt.libvirtError:
            if _alive(conn):
                raise
        return op(self._get())

    def host_info(self) -> HostInfo:
        def op(conn: libvirt.virConnect) -> HostInfo:
            return HostInfo(
                uri=conn.getURI(),
                hostname=conn.getHostname(),
                driver=conn.getType(),
                libvirt_version=format_version(conn.getLibVersion()),
                hypervisor_version=format_version(conn.getVersion()),
                vlans=conn.getLibVersion() >= VLAN_VERSION,
            )

        return self.run(op)

    def list_domains(self) -> list[DomainSummary]:
        return self.run(_list_domains)

    def domain_summary(self, uuid: str) -> DomainSummary:
        return self.run(lambda c: summarize(c.lookupByUUIDString(uuid)))


def summarize(dom: libvirt.virDomain, persistent: bool | None = None) -> DomainSummary:
    """The summary of a domain; persistent may be known already (one call for all)."""
    state, max_mem_kib, _mem, vcpus, _cpu_time = dom.info()
    return DomainSummary(
        uuid=dom.UUIDString(),
        name=dom.name(),
        state=_STATES.get(state, "unknown"),
        vcpus=vcpus,
        memory_mib=max_mem_kib // 1024,
        persistent=dom.isPersistent() == 1 if persistent is None else persistent,
    )


def _list_domains(conn: libvirt.virConnect) -> list[DomainSummary]:
    domains = []
    for dom in conn.listAllDomains():
        try:
            domains.append(summarize(dom))
        except libvirt.libvirtError as exc:
            # The domain was undefined between the listing and the lookup.
            if exc.get_error_code() != libvirt.VIR_ERR_NO_DOMAIN:
                raise
    return domains
