"""Facets that define VMs: creation, clones, hardware, options, disks, USB,
snapshots. Each method is one operation of the backend; the work is done by
the modules next to this one, unchanged."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from ...config import Config
from ...services.tasks import Task
from ..profiles import DiskBus, NicModel
from ..types import (
    AddedDisk,
    CloneKind,
    DiskSize,
    ExportFormat,
    FoundVm,
    Hardware,
    Keep,
    Limits,
    LostSnapshot,
    NewVm,
    Nic,
    Options,
    OptionsChange,
    PciDevice,
    PciGroup,
    ScanChoice,
    ScanOutcome,
    SharedFolder,
    Snapshot,
    UsbDevice,
)
from . import clone, create, disks, export, folders, hardware, options, pci, scan, snapshots, usb
from .connection import LibvirtConnection
from .errors import facet


@facet
class Creation:
    def __init__(self, conn: LibvirtConnection) -> None:
        self._conn = conn

    def create(self, config: Config, vm: NewVm) -> str:
        """Define a new VM (its disks made, copied or used in place); its uuid."""
        return create.create_vm(self._conn, config, vm)

    def prepare_clone(
        self,
        config: Config,
        uuid: str,
        kind: CloneKind,
        name: str,
        folder: str,
        *,
        confined: bool,
    ) -> Callable[[Task], dict[str, Any]]:
        """Check a clone now; the returned job copies the files, as a task."""
        plan = clone.prepare(self._conn, config, uuid, kind, name, folder, confined=confined)
        return lambda task: clone.run(self._conn, plan, task)

    def prepare_export(
        self,
        uuid: str,
        dest: Path,
        *,
        live: bool = False,
        fmt: ExportFormat = "ova",
        keep: Keep | None = None,
    ) -> Callable[[Task], dict[str, Any]]:
        """Check an export to dest now; the returned job writes it."""
        return export.prepare(self._conn, uuid, dest, live=live, fmt=fmt, keep=keep)


@facet
class HardwareFacet:
    def __init__(self, conn: LibvirtConnection) -> None:
        self._conn = conn

    def get(self, uuid: str) -> Hardware:
        return hardware.get(self._conn, uuid)

    def set_cpu_memory(
        self, uuid: str, memory_mib: int, vcpus: int, threads: int | None = None
    ) -> bool:
        """True when the change waits for the next start."""
        return hardware.set_cpu_memory(self._conn, uuid, memory_mib, vcpus, threads)

    def set_notes(self, uuid: str, notes: str) -> None:
        hardware.set_notes(self._conn, uuid, notes)

    def add_nic(self, uuid: str, network: str, model: NicModel) -> Nic:
        return hardware.add_nic(self._conn, uuid, network, model)

    def update_nic(
        self,
        uuid: str,
        mac: str,
        *,
        network: str | None = None,
        model: NicModel | None = None,
        connected: bool | None = None,
        vlans: tuple[int, ...] | None = None,
    ) -> bool:
        return hardware.update_nic(
            self._conn, uuid, mac, network=network, model=model, connected=connected, vlans=vlans
        )

    def new_mac(self, uuid: str, mac: str) -> str:
        return hardware.new_mac(self._conn, uuid, mac)

    def remove_nic(self, uuid: str, mac: str) -> None:
        hardware.remove_nic(self._conn, uuid, mac)

    def add_cdrom(self, uuid: str, path: str | None) -> tuple[str, bool]:
        """A new CD drive, with path in it or empty; its target and whether it waits."""
        return hardware.add_cdrom_drive(self._conn, uuid, path)

    def remove_cdrom(self, uuid: str, target: str) -> bool:
        return hardware.remove_cdrom(self._conn, uuid, target)

    def set_media(self, uuid: str, target: str, path: str | None) -> None:
        """Put an image in a CD drive, or eject it (None)."""
        hardware.set_media(self._conn, uuid, target, path)


@facet
class Disks:
    def __init__(self, conn: LibvirtConnection) -> None:
        self._conn = conn

    def size(self, config: Config, uuid: str, target: str) -> DiskSize:
        return disks.size(self._conn, config, uuid, target)

    def expand(self, config: Config, uuid: str, target: str, gib: int) -> DiskSize:
        return disks.expand(self._conn, config, uuid, target, gib)

    def default_dir(self, config: Config, uuid: str) -> Path:
        """Where a new disk of this VM goes."""
        return disks.default_dir(self._conn, config, uuid)

    def add(
        self,
        config: Config,
        uuid: str,
        *,
        bus: DiskBus,
        size_gib: int = 0,
        fmt: str = "qcow2",
        existing: str | None = None,
        confined: bool = False,
    ) -> AddedDisk:
        return disks.add(
            self._conn,
            config,
            uuid,
            bus=bus,
            size_gib=size_gib,
            fmt=fmt,
            existing=existing,
            confined=confined,
        )

    def remove(self, config: Config, uuid: str, target: str, *, delete_file: bool) -> list[str]:
        """Remove a disk; the files that could not be deleted."""
        return disks.remove(self._conn, config, uuid, target, delete_file=delete_file)


@facet
class OptionsFacet:
    def __init__(self, conn: LibvirtConnection) -> None:
        self._conn = conn

    def get(self, uuid: str) -> Options:
        return options.get(self._conn, uuid)

    def update(self, uuid: str, change: OptionsChange) -> bool:
        """True when the change waits for the next start."""
        return options.update(self._conn, uuid, change)

    def after_reboot(self, uuid: str) -> bool:
        """A guest rebooted itself: the end of an installation puts the disk first."""
        return options.after_install_reboot(self._conn, uuid)


@facet
class Usb:
    def __init__(self, conn: LibvirtConnection) -> None:
        self._conn = conn

    def devices(self) -> list[UsbDevice]:
        return usb.list_devices(self._conn)

    def connect(self, uuid: str, bus: int, device: int) -> UsbDevice:
        return usb.connect(self._conn, uuid, bus, device)

    def disconnect(self, uuid: str, bus: int, device: int) -> None:
        usb.disconnect(self._conn, uuid, bus, device)


@facet
class Snapshots:
    def __init__(self, conn: LibvirtConnection) -> None:
        self._conn = conn

    def all(self, uuid: str) -> list[Snapshot]:
        return snapshots.list_snapshots(self._conn, uuid)

    def limits(self, uuid: str) -> Limits:
        return snapshots.limits(self._conn, uuid)

    def check_new(self, uuid: str, name: str, description: str, memory: bool) -> str:
        """Refuses a snapshot that cannot be taken; the name it will have."""
        return snapshots.check_new(self._conn, uuid, name, description, memory)

    def take(
        self, uuid: str, name: str, description: str, task: Task | None = None
    ) -> dict[str, Any]:
        return snapshots.take(self._conn, uuid, name, description, task)

    def revert(self, uuid: str, name: str) -> None:
        snapshots.revert(self._conn, uuid, name)

    def delete(self, uuid: str, name: str) -> None:
        snapshots.delete(self._conn, uuid, name)

    def describe(self, uuid: str, name: str, label: str, description: str) -> None:
        snapshots.describe(self._conn, uuid, name, label, description)

    def lost(self, uuid: str) -> list[LostSnapshot]:
        return snapshots.lost(self._conn, uuid)

    def delete_lost(self, uuid: str, name: str) -> None:
        snapshots.delete_lost(self._conn, uuid, name)


@facet
class Scan:
    def __init__(self, conn: LibvirtConnection) -> None:
        self._conn = conn

    def found(self, top: str) -> list[FoundVm]:
        """VMs found under a folder: groups of disks, or definitions with their disks."""
        return scan.scan(self._conn, top)

    def plan(self, config: Config, top: str, choices: list[ScanChoice]) -> list[tuple[str, str]]:
        """The files the chosen imports would copy or move: (from, to)."""
        return scan.plan(self._conn, config, top, choices)

    def import_found(self, config: Config, top: str, choices: list[ScanChoice]) -> ScanOutcome:
        """Define the chosen VMs, their files kept, copied or moved into the library."""
        return scan.import_found(self._conn, config, top, choices)


@facet
class Pci:
    def __init__(self, conn: LibvirtConnection) -> None:
        self._conn = conn

    def groups(self) -> list[PciGroup]:
        return pci.groups(self._conn)

    def of_vm(self, uuid: str) -> list[PciDevice]:
        return pci.of_vm(self._conn, uuid)

    def add(self, uuid: str, group: int) -> None:
        pci.add(self._conn, uuid, group)

    def remove(self, uuid: str, address: str) -> None:
        pci.remove(self._conn, uuid, address)


@facet
class Folders:
    def __init__(self, conn: LibvirtConnection) -> None:
        self._conn = conn

    def all(self, uuid: str) -> list[SharedFolder]:
        return folders.all_folders(self._conn, uuid)

    def add(
        self, config: Config, uuid: str, name: str, path: str, *, read_only: bool
    ) -> SharedFolder:
        return folders.add(self._conn, config, uuid, name, path, read_only=read_only)

    def remove(self, uuid: str, name: str) -> None:
        folders.remove(self._conn, uuid, name)
