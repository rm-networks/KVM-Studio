"""A backend held in memory, for the tests: no hypervisor, no files touched.

It implements every operation of kvmstudio.backend.protocol.Backend with the
simplest behaviour that keeps the contract: what is created is listed, what
is deleted is gone, a missing VM is NotFound, a VM already running cannot
start again (Conflict). The contract tests run against it and against the
Linux backend alike; core tests use it where a hypervisor adds nothing.
It is never shipped.
"""

from __future__ import annotations

import contextlib
import ipaddress
import itertools
import shutil
import socket
import tempfile
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

from kvmstudio.backend.capabilities import Capabilities
from kvmstudio.backend.common.cpu import check_threads
from kvmstudio.backend.common.network_rules import bridged_default
from kvmstudio.backend.errors import Conflict, Failed, Invalid, NotFound, Unsupported
from kvmstudio.backend.events import EventSink, VmEvent
from kvmstudio.backend.profiles import DiskBus, NicModel
from kvmstudio.backend.protocol import SerialChannel
from kvmstudio.backend.types import (
    BRIDGE_PREFIX,
    AddedDisk,
    Appliance,
    BootDevice,
    Check,
    CloneKind,
    CloseAction,
    DefaultNetwork,
    DirectBoot,
    DiskRef,
    DiskSize,
    DisplayState,
    DomainState,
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
    Processor,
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
    default_dhcp,
)
from kvmstudio.config import Config
from kvmstudio.paths import library_root
from kvmstudio.services.tasks import Task

GIB = 1024**3


def _no_vm(uuid: str) -> NotFound:
    return NotFound("libvirt.no_domain", f"no domain with matching uuid '{uuid}'")


@dataclass
class FakeVm:
    uuid: str
    name: str
    vcpus: int = 2
    threads: int = 1
    memory_mib: int = 2048
    state: DomainState = "shutoff"
    persistent: bool = True
    disks: list[DiskRef] = field(default_factory=list)
    nvram: str | None = None
    metadata: dict[str, str] = field(default_factory=dict)
    notes: str = ""
    nics: list[Nic] = field(default_factory=list)
    cdroms: list[Drive] = field(default_factory=list)
    snapshots: list[Snapshot] = field(default_factory=list)
    autostart: bool = False
    on_reboot: str = "restart"
    on_crash: str = "destroy"
    profile: str | None = None

    @property
    def active(self) -> bool:
        return self.state not in ("shutoff", "crashed")

    def summary(self) -> DomainSummary:
        return DomainSummary(
            self.uuid, self.name, self.state, self.vcpus, self.memory_mib, self.persistent
        )

    def record(self) -> VmRecord:
        return VmRecord(
            uuid=self.uuid,
            name=self.name,
            active=self.active,
            disks=tuple(self.disks),
            nvram=self.nvram,
            metadata=dict(self.metadata),
            summary=self.summary(),
            notes=self.notes,
        )


@dataclass
class FakeNetwork:
    info: NetworkInfo
    spec: NetworkSpec | None = None
    forwards: list[dict[str, Any]] = field(default_factory=list)


def _no_agent(_command: str, _arguments: dict[str, Any]) -> Any:
    raise Conflict("guest.no_agent", "no agent")


class State:
    """Everything the fake hypervisor knows, shared by its facets."""

    def __init__(self) -> None:
        self.vms: dict[str, FakeVm] = {}
        self.networks: dict[str, FakeNetwork] = {}
        self.sinks: list[EventSink] = []
        self.lock = threading.RLock()
        self._ids = itertools.count(1)
        self.reachable = True
        self.works_when_closed = False
        self.update_way: UpdateWay = "page"
        self.cards: list[HostCard] = []
        self.leases: dict[str, dict[str, str]] = {}
        self.network = HostNetwork([], None)
        # Addresses that answer a ping, and the time it takes.
        self.answers: dict[str, float] = {}
        self.usb: list[UsbDevice] = []
        self.pci_groups: list[PciGroup] = []
        self.pci: dict[str, list[int]] = {}
        self.folders: dict[str, list[SharedFolder]] = {}
        self.agent: Callable[[str, dict[str, Any]], Any] = _no_agent

    def new_uuid(self) -> str:
        return f"00000000-0000-4000-8000-{next(self._ids):012x}"

    def new_mac(self) -> str:
        return "52:54:00:00:{:02x}:{:02x}".format(*divmod(next(self._ids), 256))

    def vm(self, uuid: str) -> FakeVm:
        found = self.vms.get(uuid)
        if found is None:
            raise _no_vm(uuid)
        return found

    def tell(self, uuid: str, kind: Literal["changed", "removed", "rebooted"]) -> None:
        for sink in list(self.sinks):
            sink.vm_event(VmEvent(uuid, kind))

    def add_vm(self, name: str, **values: Any) -> FakeVm:
        """A VM defined behind the core's back, as another tool would."""
        with self.lock:
            if any(v.name == name for v in self.vms.values()):
                raise Conflict("vm.exists", f"{name} already exists")
            vm = FakeVm(self.new_uuid(), name, **values)
            self.vms[vm.uuid] = vm
        self.tell(vm.uuid, "changed")
        return vm


class FakeHost:
    def __init__(self, state: State) -> None:
        self._state = state

    def info(self) -> HostInfo:
        return HostInfo("fake:///", "fake-host", "fake", "0.0.0", "0.0.0")

    def hardware(self) -> HostHardware:
        return HostHardware(8, 4, 16384, ["virtio", "sata"], ["virtio", "e1000e"], True, True, True)

    def kvm(self) -> KvmState | None:
        return None

    def memory_used_by_vms(self) -> int:
        return sum(v.memory_mib for v in self._state.vms.values() if v.active) * 1024**2


class FakeVms:
    def __init__(self, state: State) -> None:
        self._state = state

    def summaries(self) -> list[DomainSummary]:
        return [v.summary() for v in self._state.vms.values()]

    def files(self, *, live: bool = False) -> list[VmFiles]:
        return [v.record() for v in self._state.vms.values()]

    def records(self, *, live: bool = False) -> list[VmRecord]:
        return [v.record() for v in self._state.vms.values()]

    def record(self, uuid: str, *, live: bool = False) -> VmRecord:
        return self._state.vm(uuid).record()

    def set_metadata(self, uuid: str, **values: str) -> None:
        self._state.vm(uuid).metadata.update(values)

    def _repoint(self, uuid: str, new_path: Callable[[str], str]) -> None:
        vm = self._state.vm(uuid)
        vm.disks = [replace(d, path=new_path(d.path)) if d.path else d for d in vm.disks]
        if vm.nvram:
            vm.nvram = new_path(vm.nvram)

    def rebase_files(self, uuid: str, old_dir: Path, new_dir: Path) -> None:
        def moved(path: str) -> str:
            p = Path(path)
            return str(new_dir / p.relative_to(old_dir)) if p.is_relative_to(old_dir) else path

        self._repoint(uuid, moved)

    def repoint_disks(self, uuid: str, moves: Mapping[str, str]) -> None:
        vm = self._state.vm(uuid)
        vm.disks = [
            replace(d, path=moves[d.path]) if d.path is not None and d.path in moves else d
            for d in vm.disks
        ]

    def adopt_copies(self, uuid: str, copies: Mapping[str, str]) -> None:
        vm = self._state.vm(uuid)
        adopted = []
        for disk in vm.disks:
            copy = copies.get(disk.path) if disk.path is not None else None
            if copy is None:
                adopted.append(disk)
                continue
            fmt = "qcow2" if copy.endswith(".qcow2") else "raw"
            adopted.append(replace(disk, path=copy, format=fmt, backing_paths=()))
        vm.disks = adopted

    def stop_copies(self, folder: Path) -> None:
        pass

    def undefine(self, uuid: str, *, delete_nvram: bool) -> None:
        with self._state.lock:
            self._state.vm(uuid)
            del self._state.vms[uuid]
        self._state.tell(uuid, "removed")

    def snapshot_count(self, uuid: str) -> int:
        return len(self._state.vm(uuid).snapshots)

    def firmware_variables(self, uuid: str, dest: Path) -> bool | None:
        if self._state.vm(uuid).nvram is None:
            return None
        dest.write_bytes(b"vars")
        return True

    def set_firmware_variables(self, uuid: str, source: Path) -> bool:
        return self._state.vm(uuid).nvram is not None

    def tpm_state(self, uuid: str, dest: Path) -> bool | None:
        return None

    def set_tpm_state(self, uuid: str, source: Path) -> bool:
        return False

    def tpm_too_new(self, source: Path) -> bool:
        return source.read_bytes() == b"newer"

    def set_template(self, uuid: str, template: bool) -> None:
        vm = self._state.vm(uuid)
        if vm.active:
            raise Conflict("vm.not_shut_off", "Power the virtual machine off first")
        if template and vm.snapshots:
            raise Conflict("template.has_snapshots", "The virtual machine has snapshots")
        vm.metadata["template"] = "yes" if template else "no"

    def linked_clones(self, uuid: str) -> list[str]:
        self._state.vm(uuid)
        return sorted(
            v.name for v in self._state.vms.values() if v.metadata.get("linked_to") == uuid
        )

    def first_start(self, uuid: str, boot: DirectBoot) -> None:
        assert boot.kernel.is_file()
        assert boot.initrd.is_file()
        self.power(uuid, "start")

    def press_enter(self, uuid: str) -> None:
        self._state.vm(uuid)

    def ended_by_itself(self, uuid: str) -> bool:
        return not self._state.vm(uuid).active

    def power(self, uuid: str, action: PowerAction) -> None:
        vm = self._state.vm(uuid)
        if vm.active == (action == "start"):
            state = "running" if action == "start" else "not running"
            raise Conflict("libvirt.invalid_state", f"The virtual machine is {state}")
        if action == "start":
            vm.state = "running"
        elif action in ("shutdown", "poweroff"):
            vm.state = "shutoff"
        elif action in ("pause", "resume"):
            vm.state = "paused" if action == "pause" else "running"
        self._state.tell(uuid, "rebooted" if action == "reboot" else "changed")

    def rename(self, uuid: str, name: str) -> None:
        vm = self._state.vm(uuid)
        if vm.active:
            raise Conflict("libvirt.invalid_state", "cannot rename an active domain")
        if any(v.name == name for v in self._state.vms.values() if v.uuid != uuid):
            raise Conflict("libvirt.invalid_state", f"domain {name} already exists")
        vm.name = name
        self._state.tell(uuid, "changed")

    def running(self) -> list[tuple[str, str]]:
        found = [v for v in self._state.vms.values() if v.active]
        return [(v.uuid, v.name) for v in sorted(found, key=lambda v: v.name.casefold())]

    def stop_running(self, action: CloseAction) -> list[tuple[str, Any]]:
        done: list[tuple[str, Any]] = []
        for uuid, name in self.running():
            self._state.vm(uuid).state = "suspended" if action == "suspend" else "shutoff"
            self._state.tell(uuid, "changed")
            done.append((name, None))
        return done


class FakeStorage:
    def format_from_name(self, path: Path | str) -> str:
        return "qcow2" if str(path).lower().endswith(".qcow2") else "raw"

    def backing_files(
        self, path: Path, fmt: str, stop: Callable[[Path], bool] | None = None
    ) -> list[str] | None:
        return [] if Path(path).exists() else None

    def image_info(self, path: Path, fmt: str) -> dict[str, Any] | None:
        p = Path(path)
        return {"format": fmt, "virtual-size": p.stat().st_size} if p.exists() else None

    def rebase_unsafe(self, overlay: Path, backing: Path, backing_format: str | None) -> None:
        return None

    def convert(self, src: Path, src_fmt: str, dest: Path, fmt: str) -> None:
        try:
            shutil.copyfile(src, dest)
        except OSError as exc:
            raise Failed("storage.failed", str(exc)) from exc

    def create_sized(self, path: Path, size: int) -> None:
        with path.open("wb") as file:
            file.truncate(size)

    def written_parts(self, path: Path, fmt: str) -> list[tuple[int, int]]:
        return [(0, path.stat().st_size)]

    @contextlib.contextmanager
    def serve(
        self, path: Path, fmt: str, *, snapshot: str = "", write: bool = False
    ) -> Iterator[Path]:
        """Read by tests.backend.disks.FileDisk, in the place of a socket."""
        yield path

    def copy_with_progress(
        self, src: Path, src_fmt: str, dest: Path, fmt: str, on_progress: Callable[[float], None]
    ) -> None:
        dest.write_bytes(Path(src).read_bytes())
        on_progress(1.0)

    def copy_served(
        self,
        disk: ServedDisk,
        dest: Path,
        fmt: str,
        on_progress: Callable[[float], None],
        held: int,
        on_held: Callable[[int], None],
    ) -> None:
        dest.write_bytes(disk.socket.read_bytes() if disk.socket else b"")
        on_progress(1.0)

    def read_appliance(self, path: Path) -> Appliance:
        """Every file is a lone disk."""
        if not path.is_file():
            raise NotFound("import.no_file", f"{path} is not a file")
        size = path.stat().st_size
        return Appliance(path.stem, [ForeignDisk(path.name, path, "raw", size, size)])

    def extract_foreign(self, file: ForeignDisk, dest: Path) -> None:
        dest.write_bytes(b"state")

    def verify_foreign(
        self, disk: ForeignDisk, expected: tuple[str, str], on_read: Callable[[int], None]
    ) -> None:
        on_read(disk.size)

    def convert_foreign(
        self,
        disk: ForeignDisk,
        dest: Path,
        on_progress: Callable[[float], None],
        fmt: str = "qcow2",
    ) -> None:
        dest.write_bytes(disk.path.read_bytes())
        on_progress(1.0)


class FakeCreation:
    def __init__(self, state: State) -> None:
        self._state = state

    def create(self, config: Config, vm: NewVm) -> str:
        if not vm.name or "/" in vm.name:
            raise Invalid("vm.bad_name", f"invalid virtual machine name: {vm.name}")
        root = library_root(config)
        folder = (root / vm.folder if vm.folder else root) / vm.name if root else Path(vm.name)
        disk = vm.existing_disk or str(folder / f"{vm.name}.{vm.disk_format}")
        nics = [
            Nic(c.mac or self._state.new_mac(), c.network, c.model, None, True) for c in vm.nics
        ]
        created = self._state.add_vm(
            vm.name,
            vcpus=vm.vcpus,
            threads=vm.threads,
            memory_mib=vm.memory_mib,
            disks=[DiskRef("disk", "file", disk, "vda", False, (), vm.disk_format)],
            nvram=str(folder / f"{vm.name}_VARS.fd") if vm.uefi else None,
            metadata={"folder": vm.folder, "profile": vm.profile},
            nics=nics,
            profile=vm.profile,
        )
        if vm.iso:
            created.cdroms.append(Drive("sda", "sata", vm.iso, "cdrom", "raw"))
        if vm.start:
            created.state = "running"
        return created.uuid

    def prepare_export(
        self,
        uuid: str,
        dest: Path,
        *,
        live: bool = False,
        fmt: ExportFormat = "ova",
        keep: Keep | None = None,
    ) -> Callable[[Task], dict[str, Any]]:
        if self._state.vm(uuid).active and not live:
            raise Conflict("vm.not_shut_off", "Power the virtual machine off first")

        def job(_task: Task) -> dict[str, Any]:
            dest.write_bytes(b"ova")
            if keep:
                with tempfile.TemporaryDirectory() as folder:
                    keep(Path(folder))
            return {"path": str(dest)}

        return job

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
        source = self._state.vm(uuid)
        if any(v.name == name for v in self._state.vms.values()):
            raise Conflict("vm.exists", f"{name} already exists")

        def run(task: Task) -> dict[str, Any]:
            values: dict[str, Any] = {
                "vcpus": source.vcpus,
                "memory_mib": source.memory_mib,
                "metadata": {"folder": folder} | ({"linked_to": uuid} if kind == "linked" else {}),
            }
            clone = self._state.add_vm(name, **values)
            return {"uuid": clone.uuid}

        return run


class FakeHardware:
    def __init__(self, state: State) -> None:
        self._state = state

    def get(self, uuid: str) -> Hardware:
        vm = self._state.vm(uuid)
        disks = [
            Drive(d.target, "virtio", d.path, "disk", d.format)
            for d in vm.disks
            if d.device == "disk"
        ]
        return Hardware(
            vm.memory_mib, vm.vcpus, vm.active, vm.threads, disks, list(vm.cdroms), list(vm.nics)
        )

    def set_cpu_memory(
        self, uuid: str, memory_mib: int, vcpus: int, threads: int | None = None
    ) -> bool:
        vm = self._state.vm(uuid)
        threads = threads or (vm.threads if vcpus % vm.threads == 0 else 1)
        check_threads(vcpus, threads)
        vm.memory_mib, vm.vcpus, vm.threads = memory_mib, vcpus, threads
        return vm.active

    def set_notes(self, uuid: str, notes: str) -> None:
        self._state.vm(uuid).notes = notes

    def add_nic(self, uuid: str, network: str, model: NicModel) -> Nic:
        vm = self._state.vm(uuid)
        if network not in self._state.networks:
            raise NotFound("libvirt.no_network", f"network {network} not found")
        nic = Nic(self._state.new_mac(), network, model, None, True)
        vm.nics.append(nic)
        return nic

    def _nic(self, uuid: str, mac: str) -> tuple[FakeVm, int]:
        vm = self._state.vm(uuid)
        for i, nic in enumerate(vm.nics):
            if nic.mac == mac:
                return vm, i
        raise NotFound("vm.no_nic", f"no network card {mac}")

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
        vm, i = self._nic(uuid, mac)
        nic = vm.nics[i]
        vm.nics[i] = replace(
            nic,
            network=network if network is not None else nic.network,
            model=model if model is not None else nic.model,
            connected=connected if connected is not None else nic.connected,
            vlans=vlans if vlans is not None else nic.vlans,
        )
        return False

    def new_mac(self, uuid: str, mac: str) -> str:
        vm, i = self._nic(uuid, mac)
        if vm.active:
            raise Conflict("vm.not_shut_off", "Power the virtual machine off first")
        vm.nics[i] = replace(vm.nics[i], mac=self._state.new_mac())
        return vm.nics[i].mac

    def remove_nic(self, uuid: str, mac: str) -> None:
        vm, i = self._nic(uuid, mac)
        del vm.nics[i]

    def add_cdrom(self, uuid: str, path: str | None) -> tuple[str, bool]:
        vm = self._state.vm(uuid)
        target = f"sd{chr(ord('a') + len(vm.cdroms))}"
        vm.cdroms.append(Drive(target, "sata", path, "cdrom", "raw" if path else None))
        return target, vm.active

    def remove_cdrom(self, uuid: str, target: str) -> bool:
        vm = self._state.vm(uuid)
        before = len(vm.cdroms)
        vm.cdroms = [c for c in vm.cdroms if c.target != target]
        if len(vm.cdroms) == before:
            raise NotFound("vm.no_cdrom", f"no CD drive {target}")
        return vm.active

    def set_media(self, uuid: str, target: str, path: str | None) -> None:
        vm = self._state.vm(uuid)
        for i, cd in enumerate(vm.cdroms):
            if cd.target == target:
                vm.cdroms[i] = replace(cd, path=path)
                return
        raise NotFound("vm.no_cdrom", f"no CD drive {target}")


class FakeDisks:
    def __init__(self, state: State) -> None:
        self._state = state

    def _disk(self, uuid: str, target: str) -> DiskRef:
        for disk in self._state.vm(uuid).disks:
            if disk.target == target:
                return disk
        raise NotFound("vm.no_disk", f"no disk {target}")

    def size(self, config: Config, uuid: str, target: str) -> DiskSize:
        disk = self._disk(uuid, target)
        return DiskSize(target, disk.path or "", 20 * GIB, 0, True, True)

    def expand(self, config: Config, uuid: str, target: str, gib: int) -> DiskSize:
        disk = self._disk(uuid, target)
        if gib * GIB <= 20 * GIB:
            raise Invalid("disk.not_larger", "the new size must be larger than 20.0 GiB")
        return DiskSize(target, disk.path or "", gib * GIB, 0, True, True)

    def default_dir(self, config: Config, uuid: str) -> Path:
        vm = self._state.vm(uuid)
        root = library_root(config) or Path("/")
        return root / vm.name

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
        vm = self._state.vm(uuid)
        target = f"vd{chr(ord('a') + len(vm.disks))}"
        path = existing or str(self.default_dir(config, uuid) / f"{vm.name}-{len(vm.disks)}.{fmt}")
        vm.disks.append(DiskRef("disk", "file", path, target, False, (), fmt))
        return AddedDisk(target, path)

    def remove(self, config: Config, uuid: str, target: str, *, delete_file: bool) -> list[str]:
        vm = self._state.vm(uuid)
        disk = self._disk(uuid, target)
        vm.disks = [d for d in vm.disks if d.target != target]
        return [disk.path] if delete_file and disk.path else []


class FakeOptions:
    def __init__(self, state: State) -> None:
        self._state = state

    def get(self, uuid: str) -> Options:
        vm = self._state.vm(uuid)
        boot = [BootDevice("disk", d.target, Path(d.path or "").name, True) for d in vm.disks]
        return Options(
            name=vm.name,
            profile=vm.profile,
            active=vm.active,
            installed=False,
            autostart=vm.autostart,
            on_reboot=vm.on_reboot,
            on_crash=vm.on_crash,
            firmware="uefi" if vm.nvram else "bios",
            secure_boot=False,
            tpm=False,
            boot_menu=False,
            boot=boot,
            video="bochs",
            notes=vm.notes,
        )

    def update(self, uuid: str, change: OptionsChange) -> bool:
        vm = self._state.vm(uuid)
        if change.autostart is not None:
            vm.autostart = change.autostart
        if change.on_reboot is not None:
            vm.on_reboot = change.on_reboot
        if change.on_crash is not None:
            vm.on_crash = change.on_crash
        if change.profile is not None:
            vm.profile = change.profile
        return False

    def after_reboot(self, uuid: str) -> bool:
        self._state.vm(uuid)
        return False


class FakePci:
    def __init__(self, state: State) -> None:
        self._state = state

    def groups(self) -> list[PciGroup]:
        return [replace(g, vms=[(u, "") for u in self._state.pci if g.id in self._state.pci[u]])
                for g in self._state.pci_groups]  # fmt: skip

    def of_vm(self, uuid: str) -> list[PciDevice]:
        given = self._state.pci.get(uuid, [])
        return [d for g in self._state.pci_groups if g.id in given for d in g.devices]

    def add(self, uuid: str, group: int) -> None:
        self._state.pci.setdefault(uuid, []).append(group)

    def remove(self, uuid: str, address: str) -> None:
        self._state.pci.pop(uuid)


class FakeFolders:
    def __init__(self, state: State) -> None:
        self._state = state

    def all(self, uuid: str) -> list[SharedFolder]:
        return self._state.folders.get(uuid, [])

    def add(
        self, config: Config, uuid: str, name: str, path: str, *, read_only: bool
    ) -> SharedFolder:
        added = SharedFolder(name, path, read_only)
        self._state.folders.setdefault(uuid, []).append(added)
        return added

    def remove(self, uuid: str, name: str) -> None:
        kept = [f for f in self.all(uuid) if f.name != name]
        self._state.folders[uuid] = kept


class FakeUsb:
    def __init__(self, state: State) -> None:
        self._state = state

    def devices(self) -> list[UsbDevice]:
        return list(self._state.usb)

    def _find(self, bus: int, device: int) -> int:
        for i, found in enumerate(self._state.usb):
            if (found.bus, found.device) == (bus, device):
                return i
        raise NotFound("usb.not_found", f"no USB device {bus}:{device}")

    def connect(self, uuid: str, bus: int, device: int) -> UsbDevice:
        vm = self._state.vm(uuid)
        if not vm.active:
            raise Conflict("usb.vm_off", "The virtual machine is not running")
        i = self._find(bus, device)
        self._state.usb[i] = replace(self._state.usb[i], vm=uuid, vm_name=vm.name)
        return self._state.usb[i]

    def disconnect(self, uuid: str, bus: int, device: int) -> None:
        i = self._find(bus, device)
        if self._state.usb[i].vm != uuid:
            raise NotFound("usb.not_connected", "not connected to this virtual machine")
        self._state.usb[i] = replace(self._state.usb[i], vm=None, vm_name=None)


class FakeSnapshots:
    def __init__(self, state: State) -> None:
        self._state = state

    def all(self, uuid: str) -> list[Snapshot]:
        return sorted(self._state.vm(uuid).snapshots, key=lambda s: (s.created, s.name))

    def limits(self, uuid: str) -> Limits:
        return Limits(self._state.vm(uuid).active, [], False, False, free=100 * 1024**3)

    def check_new(self, uuid: str, name: str, description: str, memory: bool) -> str:
        vm = self._state.vm(uuid)
        if not name or "/" in name or " " in name:
            raise Invalid("snapshot.bad_name", f"invalid snapshot name: {name!r}")
        if any(s.name == name for s in vm.snapshots):
            raise Conflict("snapshot.exists", f"{name} already exists")
        return name

    def take(
        self, uuid: str, name: str, description: str, task: Task | None = None
    ) -> dict[str, Any]:
        vm = self._state.vm(uuid)
        parent = next((s.name for s in vm.snapshots if s.current), None)
        vm.snapshots = [replace(s, current=False) for s in vm.snapshots]
        vm.snapshots.append(Snapshot(name, description, int(time.time()), vm.state, parent, True))
        return {"name": name}

    def _find(self, uuid: str, name: str) -> FakeVm:
        vm = self._state.vm(uuid)
        if not any(s.name == name for s in vm.snapshots):
            raise NotFound("snapshot.not_found", f"no snapshot {name}")
        return vm

    def revert(self, uuid: str, name: str) -> None:
        vm = self._find(uuid, name)
        vm.snapshots = [replace(s, current=s.name == name) for s in vm.snapshots]

    def delete(self, uuid: str, name: str) -> None:
        vm = self._find(uuid, name)
        vm.snapshots = [s for s in vm.snapshots if s.name != name]

    def describe(self, uuid: str, name: str, label: str, description: str) -> None:
        vm = self._find(uuid, name)
        vm.snapshots = [
            replace(s, label=label, description=description) if s.name == name else s
            for s in vm.snapshots
        ]

    def lost(self, uuid: str) -> list[LostSnapshot]:
        return []

    def delete_lost(self, uuid: str, name: str) -> None:
        raise NotFound("snapshot.not_found", f"no snapshot {name}")


class FakeNetworks:
    def __init__(self, state: State) -> None:
        self._state = state

    def all(self) -> list[NetworkInfo]:
        return [n.info for n in self._state.networks.values()]

    def bridges(self) -> dict[str, str]:
        return {name: n.info.bridge or "" for name, n in self._state.networks.items()}

    def free_number(self) -> int:
        used = {n.info.bridge for n in self._state.networks.values()}
        return next(i for i in range(1, 100) if f"{BRIDGE_PREFIX}{i}" not in used)

    def free_subnet(self, start: int) -> ipaddress.IPv4Network:
        used = {n.info.subnet for n in self._state.networks.values()}
        third = next(i for i in range(start, 255) if f"192.168.{i}.0/24" not in used)
        return ipaddress.IPv4Network(f"192.168.{third}.0/24")

    def host_cards(self) -> list[HostCard]:
        return self._state.cards

    def leases(self, name: str) -> dict[str, str] | None:
        return self._state.leases.get(name)

    def set_bridged(self, name: str, card: str) -> None:
        raise Unsupported("net.no_bridged", "no bridged network")

    def create(self, name: str, number: int, spec: NetworkSpec, *, autostart: bool = True) -> str:
        if name in self._state.networks:
            raise Conflict("net.exists", f"{name} already exists")
        subnet = spec.subnet or self.free_subnet(100 + number)
        host = spec.host_address()
        info = NetworkInfo(
            name=name,
            uuid=self._state.new_uuid(),
            kind=spec.kind,
            forward_mode={"nat": "nat", "routed": "route"}.get(spec.kind),
            bridge=f"{BRIDGE_PREFIX}{number}",
            active=True,
            autostart=autostart,
            persistent=True,
            subnet=str(subnet),
            host_ip=str(host) if host else None,
            dhcp=spec.dhcp or default_dhcp(subnet),
            gateway=spec.gateway_mode,
            gateway_ip=spec.gateway_ip,
            vlans=spec.vlans,
        )
        self._state.networks[name] = FakeNetwork(info, spec)
        return name

    def _network(self, name: str) -> FakeNetwork:
        found = self._state.networks.get(name)
        if found is None:
            raise NotFound("libvirt.no_network", f"Network not found: {name}")
        return found

    def plan_update(self, name: str, spec: NetworkSpec) -> UpdatePlan:
        self._network(name)
        return UpdatePlan(False, ())

    def update(
        self,
        name: str,
        spec: NetworkSpec,
        *,
        stop_vms: Literal["shutdown", "poweroff"] | None = None,
    ) -> None:
        network = self._network(name)
        subnet = spec.subnet or ipaddress.IPv4Network(network.info.subnet or "192.168.100.0/24")
        network.spec = spec
        network.info = replace(
            network.info, kind=spec.kind, subnet=str(subnet), dhcp=spec.dhcp, vlans=spec.vlans
        )

    def rename(self, name: str, new_name: str) -> None:
        network = self._network(name)
        if new_name in self._state.networks:
            raise Conflict("net.exists", f"{new_name} already exists")
        del self._state.networks[name]
        network.info = replace(network.info, name=new_name)
        self._state.networks[new_name] = network

    def set_state(self, name: str, *, active: bool | None, autostart: bool | None) -> None:
        network = self._network(name)
        network.info = replace(
            network.info,
            active=network.info.active if active is None else active,
            autostart=network.info.autostart if autostart is None else autostart,
        )

    def delete(self, name: str) -> None:
        self._network(name)
        del self._state.networks[name]

    def reservations(self, name: str) -> list[Reservation]:
        return []

    def set_reservations(self, name: str, wanted: list[Reservation]) -> None:
        raise Unsupported("net.no_reservations", "none here")

    def restore_defaults(self) -> list[str]:
        made = []
        for name, kind, number in (("kvmnet1", "host_only", 1), ("kvmnet8", "nat", 8)):
            if name not in self._state.networks:
                subnet = self.free_subnet(100 + number)
                self.create(name, number, NetworkSpec(kind, subnet, True, default_dhcp(subnet)))  # type: ignore[arg-type]
                made.append(name)
        return made

    def port_forwards(self) -> dict[str, list[dict[str, Any]]]:
        return {name: list(n.forwards) for name, n in self._state.networks.items() if n.forwards}

    def set_port_forwards(self, name: str, rules: list[dict[str, Any]]) -> None:
        self._network(name).forwards = list(rules)


class FakePlatform:
    def __init__(self, state: State) -> None:
        self._state = state

    def usage(self, folder: Path) -> HostUsage:
        return HostUsage(
            12.5,
            4 * GIB,
            16 * GIB,
            100 * GIB,
            400 * GIB,
            Processor("Fake CPU", 8, 16),
            (1000, 500),
            uptime=3600,
        )

    def host_addresses(self) -> list[str]:
        return ["192.0.2.10"]

    def listening_ports(self) -> dict[str, list[int]]:
        return {"tcp": [22], "udp": []}

    def network_state(self) -> HostNetwork:
        return self._state.network

    def ping(self, address: str) -> float | None:
        return self._state.answers.get(address)

    def open_lan_port(self, port: int) -> str | None:
        return None

    def update_way(self) -> UpdateWay:
        return self._state.update_way

    def update_command(self) -> str:
        return ""

    def update_progress(self) -> Literal["", "running", "failed"]:
        return ""

    def update_to(self, version: str) -> Callable[[Task], dict[str, Any]]:
        return lambda _task: {"version": version}

    def environment_checks(self, config: Config, config_path: Path) -> list[EnvironmentCheck]:
        return [EnvironmentCheck("ok", "fake", "no hypervisor to check")]

    def uninstall_in_terminal(self, config: Config) -> int:
        raise Unsupported("uninstall.unsupported", "nothing to uninstall")

    def work_when_closed(self, wanted: bool) -> None:
        self._state.works_when_closed = wanted

    def close_lan_port(self) -> None:
        return None


class FakeIsos:
    def __init__(self, state: State) -> None:
        self._state = state

    def access(self, path: str) -> IsoAccess:
        readable = Path(path).is_file()
        problems: list[Any] = [] if readable else [("missing", path)]
        return IsoAccess(path, None, readable, problems)

    def fix_access(self, path: str) -> None:
        return None

    def cdroms(self, uuid: str) -> list[Drive]:
        return list(self._state.vm(uuid).cdroms)

    def declared_libraries(self) -> list[str] | None:
        return None

    def declare_library(self, path: Path) -> Path | None:
        return None

    def withdraw_library(self, path: Path) -> list[str]:
        return []


class FakeScan:
    def __init__(self, state: State) -> None:
        self._state = state

    def found(self, top: str) -> list[FoundVm]:
        folder = Path(top)
        if not folder.is_dir():
            raise NotFound("library.no_folder", f"{top} is not a folder")
        return [
            FoundVm(str(d), d.name, "", sorted(str(f) for f in d.iterdir() if f.is_file()))
            for d in sorted(folder.iterdir())
            if d.is_dir()
        ]

    def plan(self, config: Config, top: str, choices: list[ScanChoice]) -> list[tuple[str, str]]:
        return []

    def import_found(self, config: Config, top: str, choices: list[ScanChoice]) -> ScanOutcome:
        outcome = ScanOutcome()
        for item in self.found(top):
            if any(c.id == item.id for c in choices):
                disks = [DiskRef("disk", "file", p, "vda", False, ()) for p in item.disks[:1]]
                self._state.add_vm(item.name, disks=disks)
                outcome.imported.append(item.name)
        return outcome


class _SilentSerial:
    def start(self, on_data: Callable[[bytes], None], on_end: Callable[[], None]) -> None:
        return None

    def send(self, data: bytes) -> None:
        return None

    def close(self) -> None:
        return None


class FakeConsole:
    def __init__(self, state: State) -> None:
        self._state = state
        self._kept: list[socket.socket] = []

    def open_vnc(self, uuid: str) -> socket.socket:
        if not self._state.vm(uuid).active:
            raise Conflict("libvirt.invalid_state", "domain is not running")
        ours, theirs = socket.socketpair()
        self._kept.append(theirs)  # nothing ever comes from this display
        return ours

    def open_serial(self, uuid: str) -> SerialChannel:
        if not self._state.vm(uuid).active:
            raise Conflict("libvirt.invalid_state", "domain is not running")
        return _SilentSerial()


class FakeDisplay:
    def __init__(self, state: State) -> None:
        self._state = state

    def info(self, uuid: str) -> DisplayState:
        vm = self._state.vm(uuid)
        return DisplayState(
            ["vnc"] if vm.active else [], ["vnc"], True, True, False, vm.active, False
        )

    def enable_console(self, uuid: str) -> bool:
        return self._state.vm(uuid).active


class FakeGuestTools:
    def __init__(self, state: State) -> None:
        self._state = state

    def state(self, config: Config, uuid: str) -> GuestToolsState:
        vm = self._state.vm(uuid)
        families: dict[str, GuestFamily] = {
            "windows": "windows",
            "linux": "linux",
            "bsd": "bsd",
            "other": "other",
        }
        known = families.get(vm.metadata.get("family", ""))
        return GuestToolsState(vm.active, known, False, False, None, "unset", "true")

    def insert(self, config: Config, uuid: str, family: GuestFamily) -> tuple[str, bool]:
        raise Unsupported("guest.unsupported", "no tools CD for this backend")

    def eject(self, uuid: str) -> list[str]:
        self._state.vm(uuid)
        return []

    def agent_responds(self, uuid: str) -> bool:
        self._state.vm(uuid)
        return False

    def ask_agent(self, uuid: str, command: str, arguments: dict[str, Any]) -> Any:
        if not self._state.vm(uuid).active:
            raise Conflict("guest.no_agent", "not running")
        return self._state.agent(command, arguments)


class FakeEvents:
    def __init__(self, state: State) -> None:
        self._state = state

    def subscribe(self, sink: EventSink) -> None:
        self._state.sinks.append(sink)

    def unsubscribe(self, sink: EventSink) -> None:
        if sink in self._state.sinks:
            self._state.sinks.remove(sink)

    def ping(self) -> None:
        if not self._state.reachable:
            from kvmstudio.backend.errors import Unavailable

            raise Unavailable("libvirt.unreachable", "the fake hypervisor is away")


class FakeSetup:
    def __init__(self, state: State) -> None:
        self._state = state

    def account(self) -> str:
        return "tester"

    def host_checks(self) -> list[Check]:
        return [Check("libvirt", "ok", "fake")]

    def account_access(self) -> GroupState:
        return "not_needed"

    def grant_account_access(self) -> GroupState:
        return "member"

    def default_networks(self) -> list[DefaultNetwork]:
        names = self._state.networks
        return [
            bridged_default(FakeNetworks(self._state).all(), self._state.cards),
            DefaultNetwork("kvmnet1", "host_only", None, "kvmnet1" in names),
            DefaultNetwork("kvmnet8", "nat", None, "kvmnet8" in names),
        ]

    def create_default_networks(self) -> list[str]:
        return FakeNetworks(self._state).restore_defaults()

    def install_driver(self, name: DriverName) -> Callable[[Task], dict[str, Any]]:
        return lambda _task: {"driver": name}


class FakeUninstall:
    def plan(self, config: Config, settings_dir: Path | None = None) -> UninstallPlan:
        root = library_root(config)
        return UninstallPlan(str(root) if root else None)

    def execute(
        self,
        config: Config,
        choices: UninstallChoices,
        plan_id: str,
        settings_dir: Path | None = None,
    ) -> UninstallReport:
        return UninstallReport()

    def installed_from_package(self) -> bool:
        return False

    def package_present(self) -> bool:
        return False

    def removal_failed(self) -> bool:
        return False

    def package_command(self) -> str:
        return ""

    def remove_package(self) -> None:
        raise Unsupported("uninstall.not_packaged", "Not installed from the package")


class FakeBackend:
    capabilities = Capabilities(
        name="fake",
        virtual_networks=True,
        snapshots=True,
        linked_clones=True,
        remote_disk_copy=True,
        follow_disks=True,
        ssh_terminal=True,
        vlans=True,
        routed_network=True,
    )

    def __init__(self) -> None:
        self.state = State()
        self.host = FakeHost(self.state)
        self.vms = FakeVms(self.state)
        self.storage = FakeStorage()
        self.creation = FakeCreation(self.state)
        self.hardware = FakeHardware(self.state)
        self.disks = FakeDisks(self.state)
        self.options = FakeOptions(self.state)
        self.usb = FakeUsb(self.state)
        self.pci = FakePci(self.state)
        self.folders = FakeFolders(self.state)
        self.snapshots = FakeSnapshots(self.state)
        self.networks = FakeNetworks(self.state)
        self.platform = FakePlatform(self.state)
        self.isos = FakeIsos(self.state)
        self.scan = FakeScan(self.state)
        self.console = FakeConsole(self.state)
        self.display = FakeDisplay(self.state)
        self.guest_tools = FakeGuestTools(self.state)
        self.events = FakeEvents(self.state)
        self.setup = FakeSetup(self.state)
        self.uninstall = FakeUninstall()

    def close(self) -> None:
        return None


def _conforms() -> None:
    """mypy checks here that the fake implements the whole protocol."""
    from kvmstudio.backend.protocol import Backend

    _backend: Backend = FakeBackend()
