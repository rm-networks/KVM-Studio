"""The Windows backend on the computer of the tests, whatever it is."""

from __future__ import annotations

import contextlib
import ipaddress
import shutil
import sys
from collections.abc import Iterator
from pathlib import Path

from kvmstudio.backend.errors import Conflict
from kvmstudio.backend.types import Processor
from kvmstudio.backend.windows import WindowsBackend
from kvmstudio.backend.windows.programs import Programs, find_programs
from kvmstudio.backend.windows.system import Adapter
from kvmstudio.backend.windows.usb import HostUsb

# Fedora, then Debian and Ubuntu.
FIRMWARE = [
    Path("/usr/share/edk2/ovmf/OVMF_CODE.fd"),
    Path("/usr/share/OVMF/OVMF_CODE_4M.fd"),
]
# Fedora only.
SECURE = Path("/usr/share/edk2/ovmf")


class FakeSystem:
    """A Linux host answering as Windows would."""

    def __init__(self) -> None:
        self.fast = False
        self.enabled = 0
        self.cards: list[Adapter] = []
        self.with_session: list[bool] = []

    def account(self) -> str:
        return "tester"

    def release(self) -> str:
        return "Windows 11 (build 26100)"

    def cpu_times(self) -> tuple[int, int]:
        return 1, 2

    def processor(self) -> Processor:
        return Processor("Test CPU", 4, 8)

    def traffic(self) -> dict[str, tuple[int, int]]:
        return {"1": (0, 0)}

    def memory(self) -> tuple[int, int]:
        return 4 * 1024**3, 16 * 1024**3

    def uptime(self) -> int:
        return 3600

    def addresses(self) -> list[tuple[str, ipaddress.IPv4Interface]]:
        return [("Ethernet", ipaddress.IPv4Interface("10.20.0.5/24"))]

    def gateway(self) -> str | None:
        return "10.20.0.1"

    def ping_program(self) -> str | None:
        return None

    def adapters(self) -> list[Adapter]:
        return self.cards

    def listening_ports(self) -> dict[str, list[int]]:
        return {"tcp": [445], "udp": [5353]}

    def process_memory(self, pid: int) -> int:
        return 100 if pid else 0

    def accelerator(self) -> str | None:
        return None  # the tests need no processor feature

    def work_when_closed(self, wanted: bool) -> None: ...

    def start_with_session(self, wanted: bool) -> None:
        self.with_session.append(wanted)

    def enable_hypervisor(self) -> None:
        self.enabled += 1


def programs() -> Programs:
    if sys.platform == "win32":
        return find_programs()
    qemu, qemu_img = shutil.which("qemu-system-x86_64"), shutil.which("qemu-img")
    return Programs(
        Path(str(qemu)),
        Path(str(qemu_img)),
        next((f for f in FIRMWARE if f.exists()), FIRMWARE[0]),
        SECURE / "OVMF.qemuvars.fd",
        SECURE / "vars.secboot.json",
    )


class FakeBus:
    """The USB devices of a computer that has none, until a test plugs one in."""

    def __init__(self) -> None:
        self.plugged: list[HostUsb] = []
        # Drives a program uses.
        self.busy: set[str] = set()

    def devices(self) -> list[HostUsb]:
        return list(self.plugged)

    @contextlib.contextmanager
    def closed(self, drives: list[str]) -> Iterator[None]:
        for drive in self.busy.intersection(drives):
            raise Conflict("usb.drive_open", drive)
        yield


def open_backend(
    folder: Path, system: FakeSystem | None = None, bus: FakeBus | None = None
) -> WindowsBackend:
    return WindowsBackend(folder, programs(), system or FakeSystem(), bus or FakeBus())
