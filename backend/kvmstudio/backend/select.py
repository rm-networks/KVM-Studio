"""Which backend runs: chosen here, never by the core.

libvirt on Linux, QEMU driven directly on Windows. Tests pass a backend of their
own to `create_app`.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, cast

from ..config import state_dir
from .protocol import Backend, PlatformFacet

if TYPE_CHECKING:
    from ..config import Config


def open_backend(config: Config) -> Backend:
    if sys.platform == "win32":
        return open_windows()
    from .linux import LinuxBackend

    return LinuxBackend.open(config.libvirt.uri)


if sys.platform == "win32":
    from .windows import WindowsBackend

    def open_windows() -> WindowsBackend:
        from .windows.programs import find_programs
        from .windows.usbdk import UsbDk
        from .windows.win32 import Win32System

        return WindowsBackend(state_dir(), find_programs(), Win32System(), UsbDk())


def as_backend(given: object) -> Backend:
    """A backend from what the caller has: a backend, or a hypervisor connection."""
    if sys.platform == "win32":
        return cast("Backend", given)
    from .linux import LinuxBackend
    from .linux.connection import LibvirtConnection

    if isinstance(given, LibvirtConnection):
        return LinuxBackend(given)
    return cast("Backend", given)


def open_platform() -> PlatformFacet:
    """What the host offers without a hypervisor connection (addresses, firewall)."""
    if sys.platform == "win32":
        from .windows.host import Platform as WindowsPlatform
        from .windows.win32 import Win32System

        return WindowsPlatform(Win32System())
    from .linux.networking import Platform

    return Platform()
