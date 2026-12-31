"""Data a backend hands to the core: plain values, never a hypervisor object."""

from __future__ import annotations

import hashlib
import ipaddress
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

from .profiles import DiskBus, NicModel, VideoModel

# A full copy of every disk, or overlays reading the source's disks.
# An archive, a folder of the same files, or the disks alone in this format.
ExportFormat = Literal["ova", "ovf", "qcow2", "vmdk", "vdi", "vhdx", "raw"]
CloneKind = Literal["full", "linked"]

PowerAction = Literal["start", "shutdown", "reboot", "reset", "poweroff", "pause", "resume"]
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
class Processor:
    """The processor of the host; None for what the system does not tell."""

    model: str = ""
    cores: int | None = None
    threads: int | None = None


@dataclass(frozen=True, slots=True)
class HostUsage:
    """What the host uses now; sizes in bytes."""

    cpu_percent: float
    memory_used: int
    memory_total: int
    disk_used: int
    disk_total: int
    processor: Processor = Processor()
    # Bytes received and sent a second, None without a network card.
    network: tuple[int, int] | None = None
    # Seconds since the host started.
    uptime: int = 0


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
class VmFiles:
    """A VM as the library sees it: its files and KVM Studio's notes about it.

    The library reasons on this: where the files are, which folder the VM
    belongs to, whether two VMs share a file.
    """

    uuid: str
    name: str
    # Running, paused or saving: the hypervisor holds it.
    active: bool
    disks: tuple[DiskRef, ...]
    # UEFI variables file, None for a BIOS VM.
    nvram: str | None
    # KVM Studio's own fields kept with the VM (folder, profile, library...).
    metadata: dict[str, str]
    # State of the TPM, where it is a file of the VM like the others.
    tpm: str | None = field(default=None, kw_only=True)


@dataclass(frozen=True, slots=True)
class VmRecord(VmFiles):
    """A VM with its files, its state as the list shows it and its notes."""

    summary: DomainSummary
    # Free text the person wrote about the VM.
    notes: str


@dataclass(frozen=True, slots=True)
class HostInfo:
    """The hypervisor the backend is connected to."""

    uri: str
    hostname: str
    driver: str
    libvirt_version: str
    hypervisor_version: str
    # VLANs came late to libvirt: the backend may know them, not the installed version.
    vlans: bool = True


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

    cpus: int  # threads: what runs at the same time
    cores: int | None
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
    # One: the VLAN the card is in. Several: those it carries, tagged (a trunk).
    vlans: tuple[int, ...] = ()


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
    threads: int = 1  # of each core; vcpus counts them all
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
    # The model of the graphics card; "" without one.
    video: str = ""
    # Those the QEMU of this computer has.
    video_models: list[VideoModel] = field(default_factory=lambda: ["virtio", "bochs"])
    serial: bool = False
    # The guest can run virtual machines of its own; None where that is not a setting.
    nested: bool | None = None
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
    video: VideoModel | None = None
    serial: bool | None = None
    nested: bool | None = None
    # Changing the firmware or removing the TPM of an installed VM may leave it
    # unable to start: the interface asks first and says so here.
    confirmed: bool = False


@dataclass(slots=True)
class UsbDevice:
    """A USB device of the host, hubs aside."""

    bus: int
    device: int
    vendor_id: str
    product_id: str
    name: str
    size: int  # bytes, all its disks
    disks: list[str] = field(default_factory=list)  # sdc, ...
    mountpoints: list[str] = field(default_factory=list)
    in_use: list[str] = field(default_factory=list)  # swap, dm-0, eth1 ...
    # Keyboard, mouse: the host loses it while a VM has it.
    is_input: bool = False
    vm: str | None = None  # uuid of the running VM it is connected to
    vm_name: str | None = None


@dataclass(frozen=True, slots=True)
class PciDevice:
    address: str  # 0000:01:00.0
    name: str
    kind: str  # storage, network, graphics, audio, usb, system, other


@dataclass(slots=True)
class PciGroup:
    """Devices of the host that only go to a VM together."""

    id: int
    devices: list[PciDevice] = field(default_factory=list)
    # What the host uses of it: a card, a disk, "screen" or "system".
    in_use: list[str] = field(default_factory=list)
    vms: list[tuple[str, str]] = field(default_factory=list)  # uuid and name


@dataclass(frozen=True, slots=True)
class SharedFolder:
    """A folder of the host a VM reads and writes."""

    name: str  # what the guest mounts
    path: str
    read_only: bool
    # Set up outside KVM Studio: the guest has the rights of root there.
    as_root: bool = False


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
    # The address to keep, for a VM brought back from a backup.
    mac: str = ""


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
    threads: int = 1  # of each core; vcpus counts them all
    uefi: bool = True
    secure_boot: bool = False
    tpm: bool = False
    start: bool = False
    existing_mode: ExistingMode = "in_place"
    # More disks of the same VM, used where they are (folder scan).
    extra_disks: list[str] = field(default_factory=list)
    # A guest of LAN sharing: disks only from inside the library (F-103).
    confined: bool = False


@dataclass(frozen=True, slots=True)
class DirectBoot:
    """A Linux kernel started by the hypervisor itself, once."""

    kernel: Path
    initrd: Path
    command_line: str


@dataclass(frozen=True, slots=True)
class ForeignDisk:
    """A disk image made elsewhere, to be converted: a file, or a part of an archive."""

    name: str
    path: Path
    format: str
    # Bytes it takes in the file, and bytes the VM sees.
    size: int
    capacity: int
    # Where it starts in the archive; None when path is the image itself.
    offset: int | None = None


# What a backup holds besides the disks: the UEFI variables and the state of the TPM.
StateKind = Literal["firmware", "tpm"]


@dataclass(frozen=True, slots=True)
class Kept:
    """What the OVF format has no name for, in a backup."""

    profile: str
    disk_bus: str
    tpm: bool
    # Of each network card, in order: its model and its address.
    nics: list[tuple[str, str]]
    files: dict[StateKind, Path]
    threads: int = 1


# Called with a folder where the files may be written.
Keep = Callable[[Path], Kept]


@dataclass(frozen=True, slots=True)
class ApplianceNic:
    # The network of the computer it comes from.
    network: str
    model: NicModel
    # Its address, in a backup.
    mac: str = ""


@dataclass(slots=True)
class Appliance:
    """A VM made elsewhere, as its file describes it."""

    name: str
    disks: list[ForeignDisk] = field(default_factory=list)
    nics: list[ApplianceNic] = field(default_factory=list)
    profile: str = "other"
    system: str = ""
    memory_mib: int = 2048
    vcpus: int = 2
    threads: int = 1
    uefi: bool = False
    secure_boot: bool = False
    # Only a backup says these.
    tpm: bool = False
    disk_bus: DiskBus | None = None
    state: dict[StateKind, ForeignDisk] = field(default_factory=dict)
    notes: str = ""
    warnings: list[str] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)
    # Name of a file -> algorithm and digest of the manifest.
    sums: dict[str, tuple[str, str]] = field(default_factory=dict)


MAX_DESCRIPTION = 2000


@dataclass(frozen=True, slots=True)
class Snapshot:
    name: str
    description: str
    created: int  # seconds since the epoch
    state: str  # state of the VM in the snapshot: running, shutoff, paused...
    parent: str | None
    current: bool
    # The name given to it afterwards, free text; "" shows its own name.
    label: str = ""
    # Bytes of the memory kept with it, None when the image does not say.
    size: int | None = None


@dataclass(frozen=True, slots=True)
class LostSnapshot:
    """A snapshot found in the disks of a VM, that its definition does not know."""

    name: str
    created: int
    size: int
    files: list[str]


@dataclass(frozen=True, slots=True)
class Limits:
    running: bool
    # Targets of the disks libvirt cannot snapshot internally (not qcow2).
    raw_disks: list[str]
    # UEFI variables in a raw file (VMs made before the qcow2 NVRAM).
    raw_nvram: bool
    tpm: bool
    # Bytes free where the disks are, and the most the memory can add to them now.
    free: int = 0
    memory: int = 0


NetworkKind = Literal["host_only", "nat", "routed", "bridged", "other"]


EditableKind = Literal["host_only", "nat", "routed"]


# What DHCP announces as gateway. libvirt announces the host on a NAT network
# and nothing on a host-only one; there the host itself or another address
# (a firewall VM routing the segment) can be announced instead.
GatewayMode = Literal["host", "custom", "none"]


def default_gateway(kind: str) -> GatewayMode:
    return "none" if kind == "host_only" else "host"


# The numbers a card may be given: 0 and 4095 are reserved by the standard.
MAX_VLAN = 4094
MAX_VLANS = 64

BRIDGE_PREFIX = "kvmnet"
# The usual name of the bridged network.
BRIDGED_NAME = "kvmnet0"


MAX_NUMBER = 99


# Defaults created at first run, like VMnet1 and VMnet8.
DEFAULTS: dict[str, tuple[EditableKind, int]] = {"kvmnet1": ("host_only", 1), "kvmnet8": ("nat", 8)}


DEFAULT_SUBNET_STARTS = {"kvmnet1": 101, "kvmnet8": 108}


@dataclass(frozen=True, slots=True)
class DhcpRange:
    start: str
    end: str


@dataclass(frozen=True, slots=True)
class NetworkSpec:
    """What the editor lets the user choose for host-only and NAT networks."""

    kind: EditableKind
    subnet: ipaddress.IPv4Network | None
    host_adapter: bool
    dhcp: DhcpRange | None
    # The host's address on the network (first one when None). With libvirt it
    # is also the gateway and DNS server of a NAT network.
    host_ip: str | None = None
    # None: libvirt's default for the kind (see default_gateway).
    gateway: GatewayMode | None = None
    gateway_ip: str | None = None
    # Its cards may be put in VLANs (802.1Q).
    vlans: bool = False

    @property
    def gateway_mode(self) -> GatewayMode:
        return self.gateway or default_gateway(self.kind)

    def host_address(self) -> ipaddress.IPv4Address | None:
        if self.subnet is None:
            return None
        if self.host_ip:
            return ipaddress.IPv4Address(self.host_ip)
        return next(self.subnet.hosts())


@dataclass(frozen=True, slots=True)
class NetworkInfo:
    name: str
    uuid: str
    kind: NetworkKind
    forward_mode: str | None
    bridge: str | None
    active: bool
    autostart: bool
    persistent: bool
    subnet: str | None
    host_ip: str | None
    dhcp: DhcpRange | None
    used_by: tuple[str, ...] = field(default=())
    gateway: GatewayMode = "host"
    gateway_ip: str | None = None
    # Bridged only: the card of this computer it joins.
    interface: str | None = None
    vlans: bool = False

    @property
    def managed(self) -> bool:
        return bool(self.bridge and self.bridge.startswith(BRIDGE_PREFIX))


@dataclass(frozen=True, slots=True)
class Reservation:
    """An address the DHCP server of a network always gives to the same card."""

    mac: str
    ip: str
    # The host name given with it; "" for none.
    name: str = ""


@dataclass(frozen=True, slots=True)
class HostCard:
    """A network card of this computer a bridged network can join."""

    name: str
    description: str
    # Access points drop what comes from another address than the card's own.
    wireless: bool
    connected: bool
    # The one this computer reaches the outside with.
    default: bool


@dataclass(frozen=True, slots=True)
class HostNetwork:
    """How this computer is joined to its networks."""

    # Its cards and the bridges of the VMs, with their address.
    addresses: list[tuple[str, ipaddress.IPv4Interface]]
    gateway: str | None
    # A network of VMs that has an address here shows it on its bridge.
    bridges: bool = False
    # Whether what comes from the VMs is passed on; None when no setting says it.
    forwards: bool | None = None
    docker: bool = False


def default_dhcp(subnet: ipaddress.IPv4Network) -> DhcpRange:
    """Upper half of the subnet, as VMware does (.128 to .254 on a /24)."""
    hosts = list(subnet.hosts())
    half = hosts[len(hosts) // 2 :]
    return DhcpRange(str(half[0]), str(half[-1]))


@dataclass(frozen=True, slots=True)
class UpdatePlan:
    # The network must restart: libvirt 12 does not plug the cards of running
    # VMs back into the bridge afterwards, so those VMs are stopped first.
    restart: bool
    running: tuple[str, ...]


# What keeps the hypervisor from reading an ISO image.
IsoProblem = Literal["no_search", "no_read", "no_labels", "missing"]


@dataclass(slots=True)
class IsoAccess:
    """Whether the hypervisor can read an image, and what to change if not."""

    path: str
    identity: str | None
    readable: bool
    problems: list[tuple[IsoProblem, str]] = field(default_factory=list)
    commands: list[str] = field(default_factory=list)


# What happens to the files of a VM found in a folder.
ScanMode = Literal["keep", "copy", "move"]


@dataclass(slots=True)
class FoundVm:
    id: str  # the folder of a group of disks, or the path of a definition
    name: str
    folder: str  # library folder rebuilt from the tree
    disks: list[str]
    definition: str | None = None  # libvirt XML file
    known: str | None = None  # the libvirt VM that already uses these files
    uefi: bool = False


@dataclass(slots=True)
class ScanChoice:
    id: str
    mode: ScanMode = "keep"


@dataclass(slots=True)
class ScanOutcome:
    imported: list[str] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class DisplayState:
    """What a VM shows and shares: its displays, copy and paste, its serial console."""

    # Display types the running VM offers right now ("vnc", "spice"), and its config.
    live: list[str]
    config: list[str]
    clipboard: bool  # a copy and paste channel, now (or in the config when off)
    clipboard_config: bool  # the same, in the config: the running VM gets it at next boot
    clipboard_isolated: bool  # turned off on purpose in Options > Isolation
    active: bool
    serial: bool  # a serial console (firewalls, appliances)


# The kind of system a guest runs, for its tools CD.
UpdateWay = Literal["repository", "new_repository", "setup", "page"]
GuestFamily = Literal["windows", "linux", "bsd", "other"]


# The virtio-win ISO of the Preferences: set and usable, or what is wrong with it.
VirtioState = Literal["ok", "unset", "missing", "outside"]


@dataclass(frozen=True, slots=True)
class GuestToolsState:
    """The guest tools of a VM: its system, its agent, the tools CD."""

    active: bool
    family: GuestFamily | None
    agent: bool  # the guest agent answers
    inserted: bool  # the tools CD is in a drive
    virtio_win: str | None  # the virtio-win ISO of the Preferences, as configured
    virtio_state: VirtioState
    linux_command: str  # what to run in a Linux guest to install the tools


WINDOWS_INSTALLER = "virtio-win-guest-tools.exe"


# How a check of the host went.
CheckLevel = Literal["ok", "warn", "fail"]


# What the first-run assistant checks on the host.
CheckId = Literal[
    "cpu", "kvm", "nested", "libvirt", "programs", "npcap", "helper", "networkmanager", "folder"
]


# Whether the account may use the hypervisor: now, after a new login, or not yet.
GroupState = Literal["member", "relogin", "not_member", "no_group", "not_needed"]


@dataclass(frozen=True, slots=True)
class Check:
    id: CheckId
    level: CheckLevel
    detail: str


# Free drivers of Windows that the person installs.
DriverName = Literal["npcap", "usbdk"]
BridgeProblem = Literal["wifi", "no_card", "npcap"]


@dataclass(frozen=True, slots=True)
class DefaultNetwork:
    name: str
    kind: EditableKind | Literal["bridged"]
    subnet: str | None
    exists: bool
    # The bridged network: the card it joins, or why there is none to join.
    card: str | None = None
    problem: BridgeProblem | None = None


@dataclass(frozen=True, slots=True)
class NetworkRemoval:
    name: str
    bridge: str
    # VMs using it that stay in any case (created outside KVM Studio).
    used_by_kept: list[str]
    # VMs using it among those KVM Studio would delete.
    used_by_deleted: list[str]


@dataclass(slots=True)
class UninstallPlan:
    library_root: str | None
    vms: list[VmDeletion] = field(default_factory=list)
    running: list[str] = field(default_factory=list)
    kept_vms: list[str] = field(default_factory=list)
    extra_files: list[str] = field(default_factory=list)
    keep: list[KeptFile] = field(default_factory=list)
    networks: list[NetworkRemoval] = field(default_factory=list)
    # ISO libraries declared through the helper, and the ACL entries it added.
    iso_libraries: list[str] = field(default_factory=list)
    iso_acl_entries: int = 0
    settings: list[str] = field(default_factory=list)
    # The hypervisor does not answer: virtual machines and networks are not known, and stay.
    unreachable: bool = False

    @property
    def plan_id(self) -> str:
        """Fingerprint of what the user was shown: execution refuses any other plan."""
        data = json.dumps(asdict(self), sort_keys=True, default=str).encode()
        return hashlib.sha256(data).hexdigest()[:16]


@dataclass(frozen=True, slots=True)
class UninstallChoices:
    delete_vms: bool
    delete_networks: bool
    delete_settings: bool
    remove_iso_acls: bool = False


@dataclass(slots=True)
class UninstallReport:
    deleted_vms: list[str] = field(default_factory=list)
    failed_files: list[str] = field(default_factory=list)
    deleted_networks: list[str] = field(default_factory=list)
    kept_networks: list[str] = field(default_factory=list)
    removed_acls: list[str] = field(default_factory=list)
    # The helper could not forget the libraries or take its rights back.
    iso_failed: bool = False
    deleted_settings: bool = False


@dataclass(frozen=True, slots=True)
class ServedDisk:
    """A disk served to this computer (NBD): on a local socket, or on a port of 127.0.0.1.

    On a port, which any program reaches, both ends prove they hold the key of the
    folder keys (a keys.psk file, as QEMU reads it).
    """

    socket: Path | None = None
    port: int = 0
    keys: Path | None = None
    key_name: str = ""


KeepReason = Literal["no_library", "outside_library", "iso", "shared", "backing", "not_a_file"]


@dataclass(frozen=True, slots=True)
class KeptFile:
    path: str
    reason: KeepReason


@dataclass(slots=True)
class VmDeletion:
    uuid: str
    name: str
    delete: list[str]
    keep: list[KeptFile]
    delete_nvram: bool


@dataclass(frozen=True, slots=True)
class EnvironmentCheck:
    """One line of `kvm-studio --check`."""

    level: CheckLevel
    item: str
    message: str
