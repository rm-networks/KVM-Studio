"""Data a backend hands to the core: plain values, never a hypervisor object."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .profiles import DiskBus, NicModel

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
