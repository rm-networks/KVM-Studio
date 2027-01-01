"""Copies of a VM between two places: this computer, a Proxmox VE or an ESXi server.

Where it comes from gives a `Source`: what the VM is, and how to get its disks.
Where it goes makes a VM of it, whatever the source: `to_computer` here, and
`to_server` in pve.transfer and esxi.transfer. The source is never changed nor
removed. The VM must be powered off, and what was made is removed when the copy
fails or is cancelled.
"""

from __future__ import annotations

import contextlib
import re
import shutil
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from itertools import zip_longest
from pathlib import Path
from typing import Any, Literal, cast

from ..backend import Backend
from ..backend.profiles import DiskBus, NicModel
from ..backend.types import NewVm, NicChoice
from ..config import Config
from ..errors import ApiException
from ..paths import library_root
from ..private_files import sync_file
from . import follow
from .follow import Feed
from .library import check_folder
from .tasks import Task
from .templates import is_template
from .unfinished import Leftovers

# Reported with the result, for the interface to say.
NO_TPM = "tpm_not_copied"
NO_FIRMWARE = "firmware_not_copied"
NO_TEMPLATE = "template_not_there"

_PROFILE_OF = {"l24": "linux", "l26": "linux", "win11": "windows11", "win10": "windows10",
               "win8": "windows10", "win7": "windows10"}  # fmt: skip
# What a snapshot is called here: see backend.linux.snapshots.
_SNAPSHOT = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}")
_OSTYPE_OF = {"windows11": "win11", "windows10": "win10", "windows-server": "win11",
              "linux": "l26", "nested": "l26"}  # fmt: skip
NIC_HERE: dict[str, NicModel] = {
    "virtio": "virtio", "e1000": "e1000e", "e1000e": "e1000e",
    "rtl8139": "rtl8139", "vmxnet3": "vmxnet3",
}  # fmt: skip

# What a disk is written as on the way: qcow2, or VMDK as ESXi takes it.
Written = Literal["qcow2", "vmdk"]
Tell = Callable[[float], None]


@dataclass(frozen=True, slots=True)
class SourceDisk:
    bus: DiskBus
    # Bytes the VM sees.
    size: int
    # Writes the disk to the file, in this format, telling how far it is (0 to 1).
    write: Callable[[Task, Path, Written, Tell], None]
    # Its place in the VM, when the source is a Proxmox VE server.
    key: str | None = None


@dataclass(slots=True)
class Source:
    # The server it is on; "" for this computer.
    host: str
    name: str
    # The guest system, by its Proxmox VE name.
    ostype: str
    memory_mib: int
    sockets: int
    cores: int
    uefi: bool
    secure_boot: bool
    tpm: bool
    notes: str
    # Models of the network cards.
    nics: list[str]
    disks: list[SourceDisk]
    template: bool = False
    # Bytes written in the disks, when the server says it.
    used: int = 0
    # Room the copy takes here on the way, besides the disks themselves.
    passing: int = 0
    # Writes the UEFI boot entries; None when they cannot be taken elsewhere.
    firmware: Callable[[Path], bool | None] | None = None
    # What its disks hold: another value once the VM has run. "" when it cannot be told.
    version: str = ""
    # Last check before the copy: may ask the person to accept a key.
    unlock: Callable[[], None] = field(default=lambda: None)
    # Reads it while it runs, or with its snapshots.
    feed: Feed | None = None

    @property
    def followed(self) -> bool:
        return self.feed is not None and (self.feed.running or bool(self.feed.states))


def powered_off(state: str) -> None:
    if state != "shutoff":
        raise ApiException(409, "vm.not_shut_off", "Power the virtual machine off first")


def with_disks(disks: list[SourceDisk]) -> list[SourceDisk]:
    if not disks:
        raise ApiException(409, "pve.no_disk", "The virtual machine has no disk to copy")
    return disks


def work_folder(config: Config) -> Path:
    """The folder where disks wait on their way to a server."""
    # The folder of the VMs is only made with the first of them: its disk is the one chosen.
    places = (library_root(config), config.storage.vm_default_location)
    return next((p for p in places if p and p.is_dir()), Path(tempfile.gettempdir()))


def working_space(config: Config, source: Source) -> Path:
    """The same, once it has room for all of them."""
    space = work_folder(config)
    enough_here(space, source.used + source.passing)
    return space


def enough_here(folder: Path, needed: int) -> None:
    free = shutil.disk_usage(folder).free
    if needed > free:
        raise ApiException(409, "pve.no_space", f"{needed} bytes to copy, {free} bytes free")


def taken_up(task: Task, source: Source, folder: Path) -> bool:
    """Whether the copy goes on in the folder it had; otherwise it starts in a new one.

    What was copied of a VM that has run since is worth nothing.
    """
    left = task.leftovers
    if source.version and left.done.get("version") == source.version and folder in left.folders:
        return folder.is_dir()
    left.start_over()
    return False


def _taken(path: Path) -> int:
    """Bytes a file takes on its disk: less than its size when it has holes."""
    found = path.stat()
    blocks: int | None = getattr(found, "st_blocks", None)  # Windows does not say
    return found.st_size if blocks is None else blocks * 512


def from_computer(
    backend: Backend, uuid: str, *, live: bool = False, snapshots: bool = False
) -> Source:
    """live: it may be running, and moves then. snapshots: they go with it."""
    record = backend.vms.record(uuid)
    if not (live and record.summary.state == "running"):
        powered_off("active" if record.active else record.summary.state)
    if (live or snapshots) and not backend.capabilities.follow_disks:
        raise ApiException(409, "copy.not_here", "Not on this system")
    hardware, options = backend.hardware.get(uuid), backend.options.get(uuid)
    paths = {d.target: d for d in record.disks if d.device == "disk" and d.path}
    files: list[tuple[Path, str]] = []
    disks, version, used = [], [], 0
    for drive in hardware.disks:
        disk = paths.get(drive.target)
        if disk is None or disk.path is None:
            continue
        if disk.source_type != "file":
            raise ApiException(422, "clone.unsupported_disk", f"{disk.target} is not a file")
        info = backend.storage.image_info(Path(disk.path), disk.format)
        if info is None:
            raise ApiException(403, "clone.unreadable_disk", f"Cannot read {disk.path}")
        size, now = int(info.get("virtual-size") or 0), Path(disk.path).stat()
        version.append(f"{disk.path} {now.st_size} {now.st_mtime_ns}")
        files.append((Path(disk.path), disk.format))
        parents = backend.storage.backing_files(Path(disk.path), disk.format) or []
        used += min(size, sum(_taken(Path(p)) for p in [disk.path, *parents]))
        disks.append(
            SourceDisk(
                cast(DiskBus, drive.bus),
                size,
                _convert(backend, Path(disk.path), disk.format, size),
            )
        )
    return Source(
        host="",
        name=record.summary.name,
        ostype=_OSTYPE_OF.get(options.profile or "", "other"),
        memory_mib=hardware.memory_mib,
        sockets=1,
        cores=hardware.vcpus,
        uefi=options.firmware == "uefi",
        secure_boot=options.secure_boot,
        tpm=options.tpm,
        notes=options.notes,
        nics=[n.model if n.model in NIC_HERE else "virtio" for n in hardware.nics],
        disks=with_disks(disks),
        template=is_template(record.metadata),
        used=used,
        version="\n".join(version),
        firmware=lambda file: backend.vms.firmware_variables(uuid, file),
        feed=_feed_here(backend, uuid, files, live=live, snapshots=snapshots),
    )


def _feed_here(
    backend: Backend, uuid: str, files: list[tuple[Path, str]], *, live: bool, snapshots: bool
) -> Feed:
    found = backend.snapshots.all(uuid) if snapshots else []
    states, left = follow.lineage(
        (
            (follow.State(s.name, s.label or s.name, text, ran or s.state != "shutoff"), s.parent)
            for s in found
            for text, ran in [follow.read_note(s.description)]
        ),
        next((s.name for s in found if s.current), None),
    )

    @contextlib.contextmanager
    def read(disk: int, snapshot: str, _task: Task) -> Iterator[list[follow.Layer]]:
        path, fmt = files[disk]
        with backend.storage.serve(path, fmt, snapshot=snapshot) as socket:
            yield [follow.Layer(follow.at(socket))]

    def state() -> str:
        return backend.vms.record(uuid).summary.state

    return Feed(
        states=states,
        left=left,
        running=live and state() == "running",
        read=read,
        state=state,
        shut_down=lambda: backend.vms.power(uuid, "shutdown"),
        start=lambda: backend.vms.power(uuid, "start"),
        macs=[n.mac for n in backend.hardware.get(uuid).nics],
    )


def _convert(
    backend: Backend, path: Path, fmt: str, size: int
) -> Callable[[Task, Path, Written, Tell], None]:
    def write(task: Task, dest: Path, written: Written, tell: Tell) -> None:
        def step(part: float) -> None:
            task.measure("converting", int(part * size), size)
            tell(part)

        backend.storage.copy_with_progress(path, fmt, dest, written, step)

    return write


def to_computer(
    source: Source,
    backend: Backend,
    config: Config,
    *,
    name: str,
    folder: str,
    network: str | None,
    cut: Leftovers | None = None,
) -> Callable[[Task], dict[str, Any]]:
    """Check a copy to the library of this computer; the job makes it."""
    root = library_root(config)
    if root is None:
        raise ApiException(409, "library.no_location", "No VM location is configured")
    folder = check_folder(folder)
    parent = root / folder if folder else root
    if not parent.is_dir():
        raise ApiException(404, "library.no_folder", f"{folder or root} does not exist")
    vm_dir = parent / name
    if any(v.name == name for v in backend.vms.summaries()):
        raise ApiException(409, "vm.exists", f"{name} already exists")
    if vm_dir.exists() and not (cut and vm_dir in cut.folders):
        raise ApiException(409, "library.exists", f"{vm_dir} already exists")
    enough_here(parent, source.used + (0 if source.followed else source.passing))
    source.unlock()

    def new_vm(files: list[Path]) -> NewVm:
        macs = source.feed.macs if source.feed and source.feed.running else []
        return NewVm(
            name=name,
            folder=folder,
            profile=_PROFILE_OF.get(source.ostype, "other"),
            iso=None,
            existing_disk=str(files[0]),
            extra_disks=[str(f) for f in files[1:]],
            existing_mode="in_place",
            disk_gib=0,
            disk_bus=source.disks[0].bus,
            disk_format="qcow2",
            preallocate=False,
            memory_mib=source.memory_mib,
            vcpus=source.sockets * source.cores,
            nics=[
                NicChoice(network, NIC_HERE.get(model, "virtio"), mac)
                for model, mac in zip_longest(source.nics, macs[: len(source.nics)], fillvalue="")
                if network
            ],
            uefi=source.uefi,
            secure_boot=source.uefi and source.secure_boot,
            tpm=source.tpm,
        )

    def file_of(disk: int) -> Path:
        return vm_dir / (f"{name}-{disk + 1}.qcow2" if disk else f"{name}.qcow2")

    def moved(task: Task) -> dict[str, Any]:
        """The disks are brought in the VM once it is made."""
        assert source.feed is not None  # noqa: S101 - what makes it followed
        warnings = [NO_TPM] if source.tpm else []
        task.source, task.destination = source.host, str(parent)
        left = task.leftovers
        left.from_the_start()
        left.half_made(True)
        left.add_folder(vm_dir)
        vm_dir.mkdir()
        files, uuid = [file_of(i) for i in range(len(source.disks))], None
        try:
            for disk, file in zip(source.disks, files, strict=True):
                backend.storage.create_sized(file, disk.size)
            uuid = backend.creation.create(config, new_vm(files))
            backend.hardware.set_notes(uuid, follow.UNFINISHED)
            if source.uefi and not _firmware_here(uuid):
                warnings.append(NO_FIRMWARE)
            place = _Here(backend, uuid, files, source.notes, left)
            warnings += follow.follow(task, name, source.feed, len(files), place, vm_dir)
        except BaseException:
            if uuid is not None:
                with contextlib.suppress(Exception):
                    backend.vms.undefine(uuid, delete_nvram=True)
            shutil.rmtree(vm_dir, ignore_errors=True)
            raise
        return {"uuid": uuid, "name": name, "warnings": warnings}

    def job(task: Task) -> dict[str, Any]:
        warnings = []
        task.source, task.destination = source.host, str(parent)
        if not taken_up(task, source, vm_dir):
            task.leftovers.add_folder(vm_dir)
            vm_dir.mkdir()
            task.leftovers.mark(version=source.version, disks=0)
        uuid = None
        try:
            total, done = sum(d.size for d in source.disks) or 1, 0
            files = []
            for i, disk in enumerate(source.disks):
                dest = file_of(i)
                files.append(dest)

                def tell(part: float, done: int = done, size: int = disk.size) -> None:
                    task.report(0.97 * (done + part * size) / total, name)

                if i >= task.leftovers.done["disks"]:
                    tell(0)
                    disk.write(task, dest, "qcow2", tell)
                    sync_file(dest)  # a power cut must not leave less than what is noted
                    task.leftovers.mark(disks=i + 1)
                done += disk.size
            task.enter("creating")
            task.leftovers.last_step()
            task.leftovers.half_made(True)
            uuid = backend.creation.create(
                config,
                new_vm(files),
            )
            if source.notes:
                backend.hardware.set_notes(uuid, source.notes)
            if source.tpm:
                warnings.append(NO_TPM)
            if source.uefi and not _firmware_here(uuid):
                warnings.append(NO_FIRMWARE)
            if source.template:
                backend.vms.set_template(uuid, True)
        except BaseException as exc:
            if task.goes_on(exc):
                raise
            if uuid is not None:
                with contextlib.suppress(Exception):
                    backend.vms.undefine(uuid, delete_nvram=True)
            shutil.rmtree(vm_dir, ignore_errors=True)
            raise
        return {"uuid": uuid, "name": name, "warnings": warnings}

    def _firmware_here(uuid: str) -> bool:
        """The UEFI boot entries: without them some systems are not found at start."""
        if source.firmware is None:
            return False
        dump = vm_dir / ".efivars.raw"
        try:
            return bool(source.firmware(dump)) and backend.vms.set_firmware_variables(uuid, dump)
        except ApiException:
            return False
        finally:
            dump.unlink(missing_ok=True)

    return moved if source.followed else job


@dataclass(slots=True)
class _Here:
    """A new VM of this computer, for its disks to be written."""

    backend: Backend
    uuid: str
    files: list[Path]
    notes: str
    left: Leftovers
    taken: set[str] = field(default_factory=set)

    @contextlib.contextmanager
    def write(self, disk: int) -> Iterator[follow.Writer]:
        with self.backend.storage.serve(self.files[disk], "qcow2", write=True) as socket:
            yield follow.at(socket)

    def snapshot(self, state: follow.State, task: Task) -> None:
        name = follow.fitting(state.name, _SNAPSHOT, self.taken, 100)
        self.backend.snapshots.take(self.uuid, name, state.text, None)
        if name != state.name:
            self.backend.snapshots.describe(self.uuid, name, state.name, state.text)

    def finish(self) -> None:
        self.backend.hardware.set_notes(self.uuid, self.notes)
        self.left.last_step()
        self.left.half_made(False)

    def start(self) -> None:
        self.backend.vms.power(self.uuid, "start")
