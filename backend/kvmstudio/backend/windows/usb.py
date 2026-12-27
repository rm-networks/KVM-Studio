"""USB devices of the computer, connected to a running VM (Removable Devices).

QEMU takes the device itself, through UsbDk. It goes back to Windows when it is
disconnected or when the VM stops: nothing of it is kept in the VM.
"""

from __future__ import annotations

import contextlib
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import Protocol

from ..errors import BackendError, Conflict, NotFound
from ..types import UsbDevice
from .runtime import Runtime
from .system import Adapter

# Name of the device in QEMU: usbhost-<bus>-<address>.
_PREFIX = "usbhost-"
# QEMU looks for the device every two seconds, and UsbDk plugs it again.
ATTACH_TIMEOUT = 10.0


@dataclass(slots=True)
class HostUsb:
    """A device as Windows and UsbDk see it, hubs aside."""

    bus: int
    address: int
    vendor: int
    product: int
    name: str
    size: int = 0
    drives: list[str] = field(default_factory=list)  # E:, F:
    cards: list[str] = field(default_factory=list)  # its network cards
    is_input: bool = False


class HostBus(Protocol):
    def devices(self) -> list[HostUsb]:
        """Unsupported when UsbDk is not installed."""

    def closed(self, drives: list[str]) -> AbstractContextManager[None]:
        """Drives Windows no longer writes to; Conflict when a program uses one."""


def connected_to(runtime: Runtime, uuid: str) -> list[str]:
    """The names, in QEMU, of the devices a running VM has."""
    found = runtime.execute(uuid, "qom-list", path="/machine/peripheral")
    return [str(d["name"]) for d in found if str(d["name"]).startswith(_PREFIX)]


def _name(device: HostUsb) -> str:
    return f"{_PREFIX}{device.bus}-{device.address}"


class Usb:
    def __init__(
        self, runtime: Runtime, bus: HostBus, adapters: Callable[[], list[Adapter]]
    ) -> None:
        self._runtime = runtime
        self._bus = bus
        self._adapters = adapters

    def _read(self) -> list[tuple[HostUsb, UsbDevice]]:
        there = {_name(d): d for d in self._bus.devices()}
        owners: dict[str, tuple[str, str]] = {}
        for live in self._runtime.running():
            uuid = live.machine.uuid
            with contextlib.suppress(BackendError):  # it stops meanwhile
                for name in connected_to(self._runtime, uuid):
                    if name in there:
                        owners[name] = uuid, live.machine.name
                    else:  # unplugged: what comes in its place is not for the VM
                        self._runtime.execute(uuid, "device_del", id=name)
        cards = {a.id: a for a in self._adapters() if a.connected}
        found = []
        for name, device in there.items():
            vm, vm_name = owners.get(name, (None, None))
            shown = UsbDevice(
                bus=device.bus,
                device=device.address,
                vendor_id=f"{device.vendor:04x}",
                product_id=f"{device.product:04x}",
                name=device.name,
                size=device.size,
                disks=device.drives,
                in_use=[cards[c].name for c in device.cards if c in cards],
                is_input=device.is_input,
                vm=vm,
                vm_name=vm_name,
            )
            found.append((device, shown))
        return sorted(found, key=lambda d: (not d[1].size, d[1].is_input, d[1].name.casefold()))

    def devices(self) -> list[UsbDevice]:
        return [shown for _, shown in self._read()]

    def _find(self, bus: int, device: int) -> tuple[HostUsb, UsbDevice]:
        for found, shown in self._read():
            if (found.bus, found.address) == (bus, device):
                return found, shown
        raise NotFound("usb.not_found", f"no USB device {bus}:{device}")

    def connect(self, uuid: str, bus: int, device: int) -> UsbDevice:
        if self._runtime.state(uuid) != "running":  # QEMU opens nothing while paused
            raise Conflict("usb.vm_off", "Start the virtual machine first")
        found, shown = self._find(bus, device)
        if shown.vm == uuid:
            return shown
        if shown.vm is not None:
            raise Conflict("usb.in_vm", f"Connected to {shown.vm_name}")
        if shown.in_use:
            raise Conflict("usb.in_use", "Used by the host: " + ", ".join(shown.in_use))
        name = _name(found)
        with self._bus.closed(found.drives):
            # Its numbers are those of a socket: with its kind, no other device fits.
            self._runtime.execute(
                uuid, "device_add", driver="usb-host", id=name, bus="usb.0",
                hostbus=found.bus, hostaddr=found.address,
                vendorid=found.vendor, productid=found.product,
            )  # fmt: skip
            if not self._attached(uuid, name):
                self._remove(uuid, name)
                raise Conflict("usb.attach_failed", "UsbDk did not give the device to QEMU")
        shown.vm = uuid
        return shown

    def _attached(self, uuid: str, name: str) -> bool:
        end = time.monotonic() + ATTACH_TIMEOUT
        while time.monotonic() < end:
            path = f"/machine/peripheral/{name}"
            if self._runtime.execute(uuid, "qom-get", path=path, property="attached"):
                return True
            time.sleep(0.2)
        return False

    def _remove(self, uuid: str, name: str) -> None:
        self._runtime.execute(uuid, "device_del", id=name)

    def disconnect(self, uuid: str, bus: int, device: int) -> None:
        name = f"{_PREFIX}{bus}-{device}"
        if not self._runtime.active(uuid) or name not in connected_to(self._runtime, uuid):
            raise NotFound("usb.not_connected", "Not connected to this virtual machine")
        try:
            self._remove(uuid, name)
        except BackendError as exc:
            raise Conflict("usb.detach_failed", exc.detail) from exc
