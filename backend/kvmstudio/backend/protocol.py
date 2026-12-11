"""The interface every backend implements.

A backend is a set of facets, each grouping the operations of one area
(host, VMs, hardware, snapshots, networks, storage, console, events...).
Operations are named after what the person wants, take and return plain
values (`types`), and fail with the errors of `errors`. Nothing that belongs
to the hypervisor (an XML document, a connection object) crosses this line.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Protocol

from .capabilities import Capabilities
from .errors import BackendError
from .types import (
    CloseAction,
    DomainSummary,
    HostHardware,
    HostInfo,
    KvmState,
    PowerAction,
    VmRecord,
)


class HostFacet(Protocol):
    def info(self) -> HostInfo:
        """The hypervisor connected to."""

    def hardware(self) -> HostHardware:
        """Processors, memory and devices the host offers to a new VM."""

    def kvm(self) -> KvmState | None:
        """Hardware acceleration of the host; None when the hypervisor does not use it."""


class VmsFacet(Protocol):
    def summaries(self) -> list[DomainSummary]:
        """Every VM, as the list shows it."""

    def records(self, *, live: bool = False) -> list[VmRecord]:
        """Every VM with its files and notes. live: as it runs now, not as it will start."""

    def record(self, uuid: str, *, live: bool = False) -> VmRecord:
        """One VM; NotFound when it does not exist."""

    def set_metadata(self, uuid: str, **values: str) -> None:
        """Change some of KVM Studio's fields kept with the VM, keeping the others."""

    def rebase_files(self, uuid: str, old_dir: Path, new_dir: Path) -> None:
        """The VM's files under old_dir now live under new_dir (its folder moved)."""

    def repoint_disks(self, uuid: str, moves: Mapping[str, str]) -> None:
        """Disks moved one by one: each old path now lives at its new path."""

    def adopt_copies(self, uuid: str, copies: Mapping[str, str]) -> None:
        """Disks replaced by full copies, which have no backing file."""

    def undefine(self, uuid: str, *, delete_nvram: bool) -> None:
        """Forget the VM, with its saved state and its snapshots; its disks stay."""

    def snapshot_count(self, uuid: str) -> int:
        """How many snapshots the VM has."""

    def linked_clones(self, uuid: str) -> list[str]:
        """Names of the VMs whose disks are overlays of this VM's disks."""

    def power(self, uuid: str, action: PowerAction) -> None:
        """Start, shut down, reboot, reset or power off; Conflict if already in that state."""

    def rename(self, uuid: str, name: str) -> None:
        """A new name for a shut-off VM."""

    def running(self) -> list[tuple[str, str]]:
        """(uuid, name) of the running VMs, by name."""

    def stop_running(self, action: CloseAction) -> list[tuple[str, BackendError | None]]:
        """Suspend, shut down or power off every running VM; each name with its failure."""


class StorageFacet(Protocol):
    def format_from_name(self, path: Path | str) -> str:
        """The format a file name stands for."""

    def backing_files(
        self, path: Path, fmt: str, stop: Callable[[Path], bool] | None = None
    ) -> list[str] | None:
        """Absolute paths of the backing chain below path, or None if unreadable."""

    def image_info(self, path: Path, fmt: str) -> dict[str, Any] | None:
        """What the image says about itself, or None if unreadable."""

    def rebase_unsafe(self, overlay: Path, backing: Path, backing_format: str | None) -> None:
        """Point overlay at backing without touching data (the backing file only moved)."""

    def convert(self, src: Path, src_fmt: str, dest: Path, fmt: str) -> None:
        """A full copy of an image; Failed when it cannot be made."""


class Backend(Protocol):
    # Facets are read-only attributes: a backend may type them more precisely.
    @property
    def capabilities(self) -> Capabilities: ...

    @property
    def host(self) -> HostFacet: ...

    @property
    def vms(self) -> VmsFacet: ...

    @property
    def storage(self) -> StorageFacet: ...

    def close(self) -> None:
        """Release the connection to the hypervisor."""
