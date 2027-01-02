"""The interface every backend implements.

A backend is a set of facets, each grouping the operations of one area
(host, VMs, hardware, snapshots, networks, storage, console, events...).
Operations are named after what the person wants, take and return plain
values (`types`), and fail with the errors of `errors`. Nothing that belongs
to the hypervisor (an XML document, a connection object) crosses this line.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol

from ..config import Config
from .capabilities import Capabilities
from .errors import BackendError
from .events import EventSink
from .profiles import DiskBus, NicModel
from .types import (
    AddedDisk,
    Appliance,
    Check,
    CloneKind,
    CloseAction,
    DefaultNetwork,
    DirectBoot,
    DiskSize,
    DisplayState,
    DomainSummary,
    Drive,
    DriverName,
    EnvironmentCheck,
    ExportFormat,
    ForeignDisk,
    FoundVm,
    GroupState,
    GuestFamily,
    GuestToolsState,
    Hardware,
    HostCard,
    HostHardware,
    HostInfo,
    HostNetwork,
    HostUsage,
    IsoAccess,
    Keep,
    KvmState,
    Limits,
    LostSnapshot,
    NetworkInfo,
    NetworkSpec,
    NewVm,
    Nic,
    Options,
    OptionsChange,
    PciDevice,
    PciGroup,
    PowerAction,
    Reservation,
    ScanChoice,
    ScanOutcome,
    ServedDisk,
    SharedFolder,
    Snapshot,
    UninstallChoices,
    UninstallPlan,
    UninstallReport,
    UpdatePlan,
    UpdateWay,
    UsbDevice,
    VmFiles,
    VmRecord,
)

if TYPE_CHECKING:
    from ..services.tasks import Task


class SerialChannel(Protocol):
    """A serial console: bytes from the guest to on_data, bytes to the guest with send."""

    def start(self, on_data: Callable[[bytes], None], on_end: Callable[[], None]) -> None: ...
    def send(self, data: bytes) -> None: ...
    def close(self) -> None: ...


class ConsoleFacet(Protocol):
    def open_vnc(self, uuid: str) -> socket.socket:
        """A socket speaking RFB to the VNC display of the running VM."""

    def open_serial(self, uuid: str) -> SerialChannel:
        """The first serial console of the running VM."""


class DisplayFacet(Protocol):
    def info(self, uuid: str) -> DisplayState:
        """The displays and the copy and paste channel of a VM, now and at next start."""

    def enable_console(self, uuid: str) -> bool:
        """A VNC display and the copy and paste channel; True when it waits for a restart."""


class EventsFacet(Protocol):
    def subscribe(self, sink: EventSink) -> None:
        """Report every VM event to sink, from the backend's own thread."""

    def unsubscribe(self, sink: EventSink) -> None: ...

    def ping(self) -> None:
        """Reach the hypervisor (reconnecting if needed); fails if it is away."""


class HostFacet(Protocol):
    def info(self) -> HostInfo:
        """The hypervisor connected to."""

    def hardware(self) -> HostHardware:
        """Processors, memory and devices the host offers to a new VM."""

    def kvm(self) -> KvmState | None:
        """Hardware acceleration of the host; None when the hypervisor does not use it."""

    def memory_used_by_vms(self) -> int:
        """Bytes of host memory the running VMs hold."""


class VmsFacet(Protocol):
    def summaries(self) -> list[DomainSummary]:
        """Every VM, as the list shows it."""

    def files(self, *, live: bool = False) -> list[VmFiles]:
        """Every VM with its files: what the library needs, without reading states."""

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

    def stop_copies(self, folder: Path) -> None:
        """Ends the copies of disks a KVM Studio that is gone was making in this folder."""

    def snapshot_count(self, uuid: str) -> int:
        """How many snapshots the VM has."""

    def linked_clones(self, uuid: str) -> list[str]:
        """Names of the VMs whose disks are overlays of this VM's disks."""

    def firmware_variables(self, uuid: str, dest: Path) -> bool | None:
        """Write the UEFI variables to dest as a raw image; None when the VM has none yet
        (it never ran, or has no UEFI), False when they cannot be read."""

    def set_firmware_variables(self, uuid: str, source: Path) -> bool:
        """Give a VM that never ran these variables; False when its firmware cannot use them."""

    def tpm_state(self, uuid: str, dest: Path) -> bool | None:
        """Write the state of the TPM to dest; None without any yet, False when it cannot
        be read."""

    def set_tpm_state(self, uuid: str, source: Path) -> bool:
        """Give the TPM of a VM that never ran this state; False when it cannot use it."""

    def tpm_too_new(self, source: Path) -> bool:
        """Whether this state was made by a newer TPM emulator than the one here can read."""

    def set_template(self, uuid: str, template: bool) -> None:
        """Make a shut-off VM without snapshots a template, its disks read only, or back."""

    def first_start(self, uuid: str, boot: DirectBoot) -> None:
        """Start with this kernel, this time only; the VM ends instead of restarting."""

    def press_enter(self, uuid: str) -> None: ...

    def ended_by_itself(self, uuid: str) -> bool:
        """Whether a VM that is off was shut down by its system, not from outside."""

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

    def copy_with_progress(
        self, src: Path, src_fmt: str, dest: Path, fmt: str, on_progress: Callable[[float], None]
    ) -> None:
        """convert(), telling how far it went (0 to 1); on_progress may raise to stop it."""

    def copy_served(
        self,
        disk: ServedDisk,
        dest: Path,
        fmt: str,
        on_progress: Callable[[float], None],
        held: int,
        on_held: Callable[[int], None],
    ) -> None:
        """The same, from a disk served to this computer (NBD).

        It goes on after the held bytes a copy that was cut left in dest;
        on_held hears how many are safely there.
        """

    def create_sized(self, path: Path, size: int) -> None:
        """An empty qcow2 image of this many bytes."""

    def written_parts(self, path: Path, fmt: str) -> list[tuple[int, int]]:
        """Where (start, length) this image itself holds something, its parents left out."""

    def serve(
        self, path: Path, fmt: str, *, snapshot: str = "", write: bool = False
    ) -> AbstractContextManager[Path]:
        """The private socket (NBD) an image is served on, as it was in this snapshot."""

    def read_appliance(self, path: Path) -> Appliance:
        """The VM an OVA, an OVF or a lone disk image describes; Invalid if it cannot be used."""

    def extract_foreign(self, file: ForeignDisk, dest: Path) -> None:
        """A file of an appliance as it is, for this account only."""

    def verify_foreign(
        self, disk: ForeignDisk, expected: tuple[str, str], on_read: Callable[[int], None]
    ) -> None:
        """Failed when the disk does not have this digest (algorithm, value)."""

    def convert_foreign(
        self,
        disk: ForeignDisk,
        dest: Path,
        on_progress: Callable[[float], None],
        fmt: str = "qcow2",
    ) -> None:
        """A copy of a disk made elsewhere, read from its file or its archive."""


class CreationFacet(Protocol):
    def create(self, config: Config, vm: NewVm) -> str:
        """Define a new VM (its disks made, copied or used in place); its uuid."""

    def prepare_clone(
        self, config: Config, uuid: str, kind: CloneKind, name: str, folder: str, *, confined: bool
    ) -> Callable[[Task], dict[str, Any]]:
        """Check a clone now; the returned job copies the files, as a task."""

    def prepare_export(
        self,
        uuid: str,
        dest: Path,
        *,
        live: bool = False,
        fmt: ExportFormat = "ova",
        keep: Keep | None = None,
    ) -> Callable[[Task], dict[str, Any]]:
        """Check an export to dest now; the returned job writes it.

        live: a running VM too, as it is when the job starts (`live_backup`).
        keep: what an OVA holds besides, for a VM that comes back as it was.
        """


class HardwareFacet(Protocol):
    def get(self, uuid: str) -> Hardware: ...

    def set_cpu_memory(
        self, uuid: str, memory_mib: int, vcpus: int, threads: int | None = None
    ) -> bool:
        """True when the change waits for the next start.

        threads: of each core; None keeps them when they still fit.
        """

    def set_notes(self, uuid: str, notes: str) -> None: ...

    def add_nic(self, uuid: str, network: str, model: NicModel) -> Nic: ...

    def update_nic(
        self,
        uuid: str,
        mac: str,
        *,
        network: str | None = None,
        model: NicModel | None = None,
        connected: bool | None = None,
        vlans: tuple[int, ...] | None = None,
    ) -> bool: ...

    def new_mac(self, uuid: str, mac: str) -> str: ...

    def remove_nic(self, uuid: str, mac: str) -> None: ...

    def add_cdrom(self, uuid: str, path: str | None) -> tuple[str, bool]:
        """A new CD drive, with path in it or empty; its target and whether it waits."""

    def remove_cdrom(self, uuid: str, target: str) -> bool: ...

    def set_media(self, uuid: str, target: str, path: str | None) -> None:
        """Put an image in a CD drive, or eject it (None)."""


class DisksFacet(Protocol):
    def size(self, config: Config, uuid: str, target: str) -> DiskSize: ...

    def expand(self, config: Config, uuid: str, target: str, gib: int) -> DiskSize: ...

    def default_dir(self, config: Config, uuid: str) -> Path:
        """Where a new disk of this VM goes."""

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
    ) -> AddedDisk: ...

    def remove(self, config: Config, uuid: str, target: str, *, delete_file: bool) -> list[str]:
        """Remove a disk; the files that could not be deleted."""


class OptionsFacet(Protocol):
    def get(self, uuid: str) -> Options: ...

    def update(self, uuid: str, change: OptionsChange) -> bool:
        """True when the change waits for the next start."""

    def after_reboot(self, uuid: str) -> bool:
        """A guest rebooted itself: the end of an installation puts the disk first."""


class UsbFacet(Protocol):
    def devices(self) -> list[UsbDevice]: ...

    def connect(self, uuid: str, bus: int, device: int) -> UsbDevice: ...

    def disconnect(self, uuid: str, bus: int, device: int) -> None: ...


class PciFacet(Protocol):
    """Only with the capability `pci_passthrough`."""

    def groups(self) -> list[PciGroup]: ...

    def of_vm(self, uuid: str) -> list[PciDevice]: ...

    def add(self, uuid: str, group: int) -> None: ...

    def remove(self, uuid: str, address: str) -> None:
        """Take a device back, with the rest of its group."""


class FoldersFacet(Protocol):
    """Only with the capability `shared_folders`."""

    def all(self, uuid: str) -> list[SharedFolder]: ...

    def add(
        self, config: Config, uuid: str, name: str, path: str, *, read_only: bool
    ) -> SharedFolder: ...

    def remove(self, uuid: str, name: str) -> None: ...


class SnapshotsFacet(Protocol):
    def all(self, uuid: str) -> list[Snapshot]: ...

    def limits(self, uuid: str) -> Limits: ...

    def check_new(self, uuid: str, name: str, description: str, memory: bool) -> str:
        """Refuses a snapshot that cannot be taken; the name it will have."""

    def take(
        self, uuid: str, name: str, description: str, task: Task | None = None
    ) -> dict[str, Any]: ...

    def revert(self, uuid: str, name: str) -> None: ...

    def delete(self, uuid: str, name: str) -> None: ...

    def describe(self, uuid: str, name: str, label: str, description: str) -> None:
        """Another shown name and another description; the snapshot stays the same."""

    def lost(self, uuid: str) -> list[LostSnapshot]:
        """Snapshots in the disks that the VM does not know: they only take room."""

    def delete_lost(self, uuid: str, name: str) -> None: ...


class NetworksFacet(Protocol):
    def all(self) -> list[NetworkInfo]: ...

    def bridges(self) -> dict[str, str]:
        """Name -> bridge of every network; a network whose bridge cannot be read is left out."""

    def free_number(self) -> int: ...

    def free_subnet(self, start: int) -> ipaddress.IPv4Network:
        """A /24 that neither the host nor another network uses, from 192.168.<start>.0."""

    def create(
        self, name: str, number: int, spec: NetworkSpec, *, autostart: bool = True
    ) -> str: ...

    def plan_update(self, name: str, spec: NetworkSpec) -> UpdatePlan: ...

    def update(
        self,
        name: str,
        spec: NetworkSpec,
        *,
        stop_vms: Literal["shutdown", "poweroff"] | None = None,
    ) -> None: ...

    def host_cards(self) -> list[HostCard]:
        """The cards of this computer a bridged network can join, the usual one first."""

    def set_bridged(self, name: str, card: str) -> None:
        """Make the bridged network, or have it join another card."""

    def rename(self, name: str, new_name: str) -> None: ...

    def set_state(self, name: str, *, active: bool | None, autostart: bool | None) -> None: ...

    def delete(self, name: str) -> None: ...

    def reservations(self, name: str) -> list[Reservation]:
        """Addresses the DHCP server keeps for some cards."""

    def set_reservations(self, name: str, wanted: list[Reservation]) -> None:
        """All of them at once, at work without a restart."""

    def leases(self, name: str) -> dict[str, str] | None:
        """The address its DHCP server gave to each MAC; None when it does not tell."""

    def restore_defaults(self) -> list[str]:
        """The default networks made again where they are missing; their names."""

    def port_forwards(self) -> dict[str, list[dict[str, Any]]]:
        """Forwarding rules of every network, as the helper keeps them."""

    def set_port_forwards(self, name: str, rules: list[dict[str, Any]]) -> None:
        """Root operation: the helper checks every rule and asks for the password."""


class PlatformFacet(Protocol):
    """What the host offers without a hypervisor: its addresses, its ports, its firewall."""

    def host_addresses(self) -> list[str]: ...

    def usage(self, folder: Path) -> HostUsage:
        """Processors, memory, and the file system holding folder."""

    def listening_ports(self) -> dict[str, list[int]]: ...

    def network_state(self) -> HostNetwork: ...

    def ping(self, address: str) -> float | None:
        """Milliseconds, None without an answer; Unsupported when it cannot be asked."""

    def open_lan_port(self, port: int) -> str | None:
        """Let the local network reach port; the firewall that was opened, if any."""

    def environment_checks(self, config: Config, config_path: Path) -> list[EnvironmentCheck]:
        """The configuration and the host, as `kvm-studio --check` reports them."""

    def uninstall_in_terminal(self, config: Config) -> int:
        """`kvm-studio --uninstall`: the uninstall assistant's questions, in a terminal."""

    def work_when_closed(self, wanted: bool) -> None:
        """Whether the system starts `kvm-studio --scheduled` from time to time."""

    def update_way(self) -> UpdateWay:
        """How KVM Studio is updated here: by the system, by its setup, or by hand."""

    def update_command(self) -> str:
        """The same in a terminal, "" when there is nothing to type."""

    def update_progress(self) -> Literal["", "running", "failed"]: ...

    def update_to(self, version: str) -> Callable[[Task], dict[str, Any]]:
        """The work of a task that puts this version in."""

    def close_lan_port(self) -> None:
        """Take back what open_lan_port opened (asks for no password)."""


class IsosFacet(Protocol):
    def access(self, path: str) -> IsoAccess:
        """Whether QEMU can read the image at path, and what keeps it from it."""

    def fix_access(self, path: str) -> None:
        """Grant QEMU the rights it needs inside an ISO library (asks for the password)."""

    def cdroms(self, uuid: str) -> list[Drive]:
        """The CD drives of a VM, as it runs now."""

    def declared_libraries(self) -> list[str] | None:
        """Folders whose rights may be fixed; None when nothing keeps such a list."""

    def declare_library(self, path: Path) -> Path | None:
        """Declare a new ISO library; the folder as checked, None when not declared."""

    def withdraw_library(self, path: Path) -> list[str]:
        """Forget an ISO library; the rights taken back."""


class ScanFacet(Protocol):
    def found(self, top: str) -> list[FoundVm]:
        """VMs found under a folder: groups of disks, or definitions with their disks."""

    def plan(self, config: Config, top: str, choices: list[ScanChoice]) -> list[tuple[str, str]]:
        """The files the chosen imports would copy or move: (from, to)."""

    def import_found(self, config: Config, top: str, choices: list[ScanChoice]) -> ScanOutcome:
        """Define the chosen VMs, their files kept, copied or moved into the library."""


class GuestToolsFacet(Protocol):
    def state(self, config: Config, uuid: str) -> GuestToolsState:
        """Its system, whether its agent answers, whether the tools CD is in."""

    def insert(self, config: Config, uuid: str, family: GuestFamily) -> tuple[str, bool]:
        """Put the tools CD in; the drive and whether it waits for a restart."""

    def eject(self, uuid: str) -> list[str]:
        """Take the tools CD out, putting back what was there; the drives."""

    def agent_responds(self, uuid: str) -> bool: ...

    def ask_agent(self, uuid: str, command: str, arguments: dict[str, Any]) -> Any:
        """A command of its agent; guest.no_agent without one, guest.refused if it says no."""


class SetupFacet(Protocol):
    def account(self) -> str:
        """The name of the account running KVM Studio."""

    def host_checks(self) -> list[Check]:
        """Processor, KVM, nested virtualization, libvirt: what the first run checks."""

    def account_access(self) -> GroupState:
        """Whether this account may use the hypervisor (the libvirt group)."""

    def grant_account_access(self) -> GroupState:
        """Ask for this account to be granted access (password asked by polkit)."""

    def default_networks(self) -> list[DefaultNetwork]:
        """kvmnet1 and kvmnet8: present, or the subnet they would get."""

    def create_default_networks(self) -> list[str]:
        """Create the missing default networks; their names."""

    def install_driver(self, name: DriverName) -> Callable[[Task], dict[str, Any]]:
        """Bring the installer of a free driver, which the person goes through."""


class UninstallFacet(Protocol):
    def plan(self, config: Config, settings_dir: Path | None = None) -> UninstallPlan:
        """What removing KVM Studio would delete and keep."""

    def execute(
        self,
        config: Config,
        choices: UninstallChoices,
        plan_id: str,
        settings_dir: Path | None = None,
    ) -> UninstallReport:
        """Delete what the plan said, if nothing changed since."""

    def installed_from_package(self) -> bool: ...

    def package_present(self) -> bool:
        """False once the package removal took the application files away."""

    def removal_failed(self) -> bool:
        """The package manager gave up: its journal says why."""

    def package_command(self) -> str:
        """The same removal, by hand in a terminal."""

    def remove_package(self) -> None:
        """Remove the package itself (asks for the password)."""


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

    @property
    def creation(self) -> CreationFacet: ...

    @property
    def hardware(self) -> HardwareFacet: ...

    @property
    def disks(self) -> DisksFacet: ...

    @property
    def options(self) -> OptionsFacet: ...

    @property
    def usb(self) -> UsbFacet: ...

    @property
    def pci(self) -> PciFacet: ...

    @property
    def folders(self) -> FoldersFacet: ...

    @property
    def snapshots(self) -> SnapshotsFacet: ...

    @property
    def networks(self) -> NetworksFacet: ...

    @property
    def platform(self) -> PlatformFacet: ...

    @property
    def isos(self) -> IsosFacet: ...

    @property
    def scan(self) -> ScanFacet: ...

    @property
    def console(self) -> ConsoleFacet: ...

    @property
    def display(self) -> DisplayFacet: ...

    @property
    def guest_tools(self) -> GuestToolsFacet: ...

    @property
    def events(self) -> EventsFacet: ...

    @property
    def setup(self) -> SetupFacet: ...

    @property
    def uninstall(self) -> UninstallFacet: ...

    def close(self) -> None:
        """Release the connection to the hypervisor."""
