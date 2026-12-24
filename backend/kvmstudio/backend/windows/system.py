"""What the backend asks of the operating system, whatever answers."""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from typing import Protocol

from ..common.meters import Traffic
from ..types import Processor


@dataclass(frozen=True, slots=True)
class Adapter:
    """A network card of the computer."""

    id: str  # "{GUID}", which stays when the card is renamed
    name: str
    description: str
    mac: bytes
    wireless: bool
    connected: bool
    default: bool  # the one the computer reaches the outside with
    index: int = 0  # its number, for the tables of addresses and routes


class System(Protocol):
    def account(self) -> str:
        """The name of the account running KVM Studio."""

    def release(self) -> str:
        """The system and its version, as a person names it."""

    def cpu_times(self) -> tuple[int, int]:
        """(busy, total) time of all the processors since the start."""

    def processor(self) -> Processor:
        """Its model, its cores and its threads."""

    def traffic(self) -> Traffic:
        """What the physical network cards carried since the start."""

    def memory(self) -> tuple[int, int]:
        """(used, total) bytes."""

    def uptime(self) -> int:
        """Seconds since Windows started."""

    def addresses(self) -> list[tuple[str, ipaddress.IPv4Interface]]:
        """The IPv4 addresses of the host, loopback left out, with their interface."""

    def gateway(self) -> str | None:
        """The address the computer reaches the outside through."""

    def ping_program(self) -> str | None: ...

    def adapters(self) -> list[Adapter]:
        """The Ethernet and Wi-Fi cards, plugged in or not."""

    def listening_ports(self) -> dict[str, list[int]]:
        """TCP ports something listens on, and UDP ports in use."""

    def process_memory(self, pid: int) -> int:
        """Bytes of memory a process holds, 0 when it is gone."""

    def accelerator(self) -> str | None:
        """QEMU's name for the hypervisor of the host, None when it is not available."""

    def start_with_session(self, wanted: bool) -> None:
        """Whether KVM Studio starts VMs when the person signs in."""

    def work_when_closed(self, wanted: bool) -> None:
        """Whether Windows starts what is scheduled from time to time."""

    def enable_hypervisor(self) -> None:
        """Turn the hypervisor on (asks for an administrator); Failed or Denied otherwise."""
