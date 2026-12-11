"""Which backend runs: chosen by the configuration, never by the core.

The libvirt backend is the only one shipped. Tests pass a backend of their
own to `create_app`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .protocol import Backend, PlatformFacet

if TYPE_CHECKING:
    from ..config import Config


def open_backend(config: Config) -> Backend:
    from .linux import LinuxBackend

    return LinuxBackend.open(config.libvirt.uri)


def as_backend(given: object) -> Backend:
    """A backend from what the caller has: a backend, or a hypervisor connection."""
    from .linux import LinuxBackend
    from .linux.connection import LibvirtConnection

    if isinstance(given, LibvirtConnection):
        return LinuxBackend(given)
    return given  # type: ignore[return-value]


def open_platform() -> PlatformFacet:
    """What the host offers without a hypervisor connection (addresses, firewall)."""
    from .linux.networking import Platform

    return Platform()
