"""Data a backend hands to the core: plain values, never a hypervisor object."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

DomainState = Literal[
    "running", "paused", "shutting_down", "shutoff", "crashed", "suspended", "unknown"
]


@dataclass(frozen=True, slots=True)
class DomainSummary:
    """A VM as the list shows it."""

    uuid: str
    name: str
    state: DomainState
    vcpus: int
    memory_mib: int
    persistent: bool


@dataclass(frozen=True, slots=True)
class HostInfo:
    """The hypervisor the backend is connected to."""

    uri: str
    hostname: str
    driver: str
    libvirt_version: str
    hypervisor_version: str
