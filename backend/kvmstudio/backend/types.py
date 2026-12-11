"""Data a backend hands to the core: plain values, never a hypervisor object."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from .profiles import DiskBus, NicModel

# A full copy of every disk, or overlays reading the source's disks.
CloneKind = Literal["full", "linked"]

PowerAction = Literal["start", "shutdown", "reboot", "reset", "poweroff"]
# What to do with the running VMs when KVM Studio closes.
CloseAction = Literal["suspend", "shutdown", "poweroff"]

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
class DiskRef:
    """A storage device of a VM, as its definition gives it."""

    device: str  # "disk", "cdrom", "floppy", "lun"
    source_type: str  # "file", "block", "volume", "network"...
    path: str | None  # file or block device path, when there is one
    target: str
    readonly: bool
    backing_paths: tuple[str, ...]  # chain reported by the hypervisor, top first
    format: str = "raw"  # format of the definition; read as raw without one


@dataclass(frozen=True, slots=True)
class VmRecord:
    """A VM with what its definition says about its files and KVM Studio's notes.

    The library reasons on this: where the files are, which folder the VM
    belongs to, whether two VMs share a file.
    """

    summary: DomainSummary
    # Running, paused or saving: the hypervisor holds it.
    active: bool
    disks: tuple[DiskRef, ...]
    # UEFI variables file, None for a BIOS VM.
    nvram: str | None
    # KVM Studio's own fields kept with the VM (folder, profile, library...).
    metadata: dict[str, str]
    # Free text the person wrote about the VM.
    notes: str

    @property
    def uuid(self) -> str:
        return self.summary.uuid

    @property
    def name(self) -> str:
        return self.summary.name


@dataclass(frozen=True, slots=True)
class HostInfo:
    """The hypervisor the backend is connected to."""

    uri: str
    hostname: str
    driver: str
    libvirt_version: str
    hypervisor_version: str


KvmProblem = Literal[
    "no_cpu_support",  # neither vmx nor svm: disabled in the firmware, or no support
    "reboot_needed",  # the running kernel's modules are gone (kernel update)
    "module_not_loaded",  # kvm_intel / kvm_amd not loaded
    "no_dev_kvm",  # module loaded, still no /dev/kvm
    "dev_kvm_denied",  # /dev/kvm not readable and writable by this account
]


@dataclass(frozen=True, slots=True)
class KvmState:
    """Hardware acceleration of the host, read again at each start."""

    vendor: Literal["intel", "amd"] | None
    module: str | None
    problem: KvmProblem | None
    # None when unknown (no module loaded).
    nested: bool | None
    kernel: str


@dataclass(frozen=True, slots=True)
class HostHardware:
    """What the host offers to a new VM."""

    cpus: int
    memory_mib: int
    disk_buses: list[DiskBus]
    nic_models: list[NicModel]
    uefi: bool
    secure_boot: bool
    tpm: bool


MAX_NICS = 10


MAX_NOTES = 10000


@dataclass(frozen=True, slots=True)
class Nic:
    mac: str
    network: str | None
    model: str
    target: str | None
    connected: bool


@dataclass(frozen=True, slots=True)
class Drive:
    target: str
    bus: str
    path: str | None
    device: str
    format: str | None


@dataclass(slots=True)
class Hardware:
    memory_mib: int
    vcpus: int
    active: bool
    disks: list[Drive] = field(default_factory=list)
    cdroms: list[Drive] = field(default_factory=list)
    nics: list[Nic] = field(default_factory=list)


Firmware = Literal["uefi", "bios"]


RebootAction = Literal["restart", "destroy"]


CrashAction = Literal["destroy", "restart", "preserve"]


BootKind = Literal["disk", "cdrom", "nic"]


@dataclass(frozen=True, slots=True)
class BootDevice:
    kind: BootKind
    id: str  # disk target ("vda", "sdb") or MAC address
    detail: str  # file name or network
    enabled: bool


@dataclass(slots=True)
class Options:
    name: str
    profile: str | None
    active: bool
    installed: bool
    autostart: bool
    on_reboot: str
    on_crash: str
    firmware: Firmware
    secure_boot: bool
    tpm: bool
    boot_menu: bool
    boot: list[BootDevice] = field(default_factory=list)
    clipboard: bool = True
    reset_nvram_pending: bool = False
    notes: str = ""


@dataclass(slots=True)
class OptionsChange:
    profile: str | None = None
    autostart: bool | None = None
    on_reboot: RebootAction | None = None
    on_crash: CrashAction | None = None
    firmware: Firmware | None = None
    secure_boot: bool | None = None
    tpm: bool | None = None
    boot_menu: bool | None = None
    # Every bootable device in order; the enabled ones get a <boot order>.
    boot: list[tuple[BootKind, str, bool]] | None = None
    clipboard: bool | None = None
    # Changing the firmware or removing the TPM of an installed VM may leave it
    # unable to start: the interface asks first and says so here.
    confirmed: bool = False


@dataclass(slots=True)
class UsbStorage:
    bus: int
    device: int
    vendor_id: str
    product_id: str
    name: str
    size: int  # bytes, all its disks
    disks: list[str] = field(default_factory=list)  # sdc, ...
    mountpoints: list[str] = field(default_factory=list)
    in_use: list[str] = field(default_factory=list)  # swap, dm-0 ...
    vm: str | None = None  # uuid of the running VM it is connected to
    vm_name: str | None = None


MAX_GIB = 64 * 1024


@dataclass(frozen=True, slots=True)
class DiskSize:
    target: str
    path: str
    capacity: int  # bytes the guest sees
    allocation: int  # bytes used on the host
    expandable: bool
    # The file can go with the disk: in the library, used by no other VM.
    deletable: bool = False


@dataclass(frozen=True, slots=True)
class AddedDisk:
    target: str
    path: str


# What happens to an existing disk: used where it is (no folder is made for
# the VM), copied into the VM's folder, or moved there.
ExistingMode = Literal["in_place", "copy", "move"]


@dataclass(slots=True)
class NicChoice:
    network: str
    model: NicModel


@dataclass(slots=True)
class NewVm:
    name: str
    folder: str
    profile: str
    iso: str | None
    existing_disk: str | None
    disk_gib: int
    disk_bus: DiskBus
    disk_format: str
    preallocate: bool
    memory_mib: int
    vcpus: int
    nics: list[NicChoice] = field(default_factory=list)
    uefi: bool = True
    secure_boot: bool = False
    tpm: bool = False
    start: bool = False
    existing_mode: ExistingMode = "in_place"
    # More disks of the same VM, used where they are (folder scan).
    extra_disks: list[str] = field(default_factory=list)
    # A guest of LAN sharing: disks only from inside the library (F-103).
    confined: bool = False


MAX_DESCRIPTION = 2000


@dataclass(frozen=True, slots=True)
class Snapshot:
    name: str
    description: str
    created: int  # seconds since the epoch
    state: str  # state of the VM in the snapshot: running, shutoff, paused...
    parent: str | None
    current: bool


@dataclass(frozen=True, slots=True)
class Limits:
    running: bool
    # Targets of the disks libvirt cannot snapshot internally (not qcow2).
    raw_disks: list[str]
    # UEFI variables in a raw file (VMs made before the qcow2 NVRAM).
    raw_nvram: bool
    tpm: bool
