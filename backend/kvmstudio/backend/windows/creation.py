"""New VMs: from the assistant, by cloning, and out to an OVA file."""

from __future__ import annotations

import os
import random
import shutil
from collections.abc import Callable
from copy import deepcopy
from functools import partial
from pathlib import Path
from typing import Any
from uuid import uuid4

from ... import rules
from ...config import Config
from ...names import is_file_name
from ...paths import LIBRARY_KEY, confine, in_library, library_root, noted_root, resolve
from ...services.library import check_folder
from ...services.tasks import Task
from ..common import ova, ovf, qemu_img
from ..common.cpu import check_threads
from ..common.disk_files import existing_disk, move_file
from ..errors import Conflict, Denied, Failed, Invalid, NotFound
from ..profiles import PROFILES, DiskBus
from ..types import MAX_NICS, CloneKind, ExportFormat, Keep, Kept, NewVm
from . import disk_images, kept_state, live_copy
from .networks import Networks
from .runtime import Runtime, not_running_elsewhere
from .store import Card, Disk, Machine, Store
from .vms import not_running

PREFIXES: dict[str, str] = {"virtio": "vd", "scsi": "sd", "sata": "sd", "ide": "sd", "nvme": "nvme"}


def new_mac(store: Store, *machines: Machine) -> str:
    """An address no VM has, these ones included; 52:54:00 is the prefix QEMU uses."""
    taken = {c.mac for m in [*store.all(), *machines] for c in m.nics}
    while True:
        mac = "52:54:00:" + ":".join(f"{random.randint(0, 255):02x}" for _ in range(3))  # noqa: S311
        if mac not in taken:
            return mac


def free_target(bus: str, *machines: Machine) -> str:
    """The next name of a drive: vda, sda, nvme0n1..."""
    used = {d.target for m in machines for d in m.disks}
    names = (
        (f"nvme{i}n1" for i in range(16))
        if bus == "nvme"
        else (PREFIXES[bus] + chr(97 + i) for i in range(26))
    )
    for name in names:
        if name not in used:
            return name
    raise Invalid("vm.too_many_disks", f"no free {bus} slot")


def new_vm_dir(config: Config, store: Store, name: str, folder: str) -> tuple[Path, str]:
    """The folder a new VM will have, and its library folder; nothing is made yet."""
    if not is_file_name(name, windows=True):
        raise Invalid("vm.bad_name", f"invalid virtual machine name: {name}")
    folder = check_folder(folder)
    root = library_root(config)
    if root is None:
        raise Conflict("library.no_location", "No VM location is configured")
    parent = root / folder if folder else root
    if not parent.is_dir():
        raise NotFound("library.no_folder", f"{folder or root} does not exist")
    store.check_name(name)
    return parent / name, folder


class Creation:
    def __init__(
        self,
        store: Store,
        runtime: Runtime,
        networks: Networks,
        machine_type: Callable[[], str],
    ) -> None:
        self._store = store
        self._runtime = runtime
        self._networks = networks
        self._machine_type = machine_type

    # From the assistant

    def create(self, config: Config, vm: NewVm) -> str:
        vm_dir, folder = self._check(config, vm)
        iso = None
        if vm.iso:
            iso = confine(vm.iso, config)
            rules.iso_from_a_library(iso, config, vm.iso)
        in_place = vm.existing_disk is not None and vm.existing_mode == "in_place"
        profile = PROFILES[vm.profile]
        machine = Machine(
            uuid=str(uuid4()),
            name=vm.name,
            memory_mib=vm.memory_mib,
            vcpus=vm.vcpus,
            threads=vm.threads,
            machine=self._machine_type(),
            video=profile.video,
            serial=profile.serial,
            nested=profile.family != "windows",
            metadata={"folder": folder, "profile": profile.id, LIBRARY_KEY: noted_root(config)},
        )
        if not in_place:
            vm_dir.mkdir(parents=True)
        moved: tuple[Path, Path] | None = None
        try:
            if vm.existing_disk is not None:
                moved = self._existing(config, vm, machine, vm_dir)
            elif vm.disk_gib > 0:
                self._new_disk(vm, machine, vm_dir)
            if vm.uefi:
                machine.secure_boot = vm.secure_boot
                variables = partial(kept_state.variables_name, secure_boot=vm.secure_boot)
                machine.nvram = str(_state_file(variables, vm, vm_dir, config, in_place=in_place))
            if vm.tpm:
                machine.tpm = str(
                    _state_file(kept_state.tpm_name, vm, vm_dir, config, in_place=in_place)
                )
            machine.disks.append(
                Disk(
                    free_target("sata", machine), "sata", str(iso) if iso else None, "raw", "cdrom"
                )
            )
            for nic in vm.nics:
                mac = nic.mac or new_mac(self._store, machine)
                machine.nics.append(Card(mac, nic.network, nic.model))
            # The disk first: an empty one lets the CD boot, an installed one is used.
            for device in (*machine.drives("disk")[:1], *machine.drives("cdrom")):
                machine.boot.append((device.device, device.target))
            self._store.add(machine)
        except Exception:
            if moved is not None:
                move_file(*moved)  # the disk goes back where it was
            if not in_place:
                shutil.rmtree(vm_dir, ignore_errors=True)
            raise
        if vm.start:
            # The VM exists from here on: a failed start leaves it, with its files.
            self._runtime.power(machine.uuid, "start")
        return machine.uuid

    def _check(self, config: Config, vm: NewVm) -> tuple[Path, str]:
        if vm.profile not in PROFILES:
            raise Invalid("vm.bad_profile", f"unknown profile {vm.profile}")
        if len(vm.nics) > MAX_NICS:
            raise Invalid("vm.too_many_nics", f"at most {MAX_NICS} network cards")
        if vm.disk_format not in ("qcow2", "raw"):
            raise Invalid("vm.bad_format", "disk format must be qcow2 or raw")
        check_threads(vm.vcpus, vm.threads)
        if vm.secure_boot and not vm.uefi:
            raise Invalid("vm.secure_boot_needs_uefi", "Secure Boot needs UEFI")
        vm_dir, folder = new_vm_dir(config, self._store, vm.name, vm.folder)
        for nic in vm.nics:
            self._networks.check_known(nic.network)
        in_place = vm.existing_disk is not None and vm.existing_mode == "in_place"
        if not in_place and vm_dir.exists():
            raise Conflict("library.exists", f"{vm_dir} already exists")
        return vm_dir, folder

    def _new_disk(self, vm: NewVm, machine: Machine, vm_dir: Path) -> None:
        path = vm_dir / f"{vm.name}.{vm.disk_format}"
        try:
            qemu_img.create(path, vm.disk_format, vm.disk_gib, preallocate=vm.preallocate)
        except qemu_img.QemuImgError as exc:
            raise Failed("vm.disk_failed", str(exc)) from exc
        target = free_target(vm.disk_bus, machine)
        machine.disks.append(Disk(target, vm.disk_bus, str(path), vm.disk_format))

    def _existing(
        self, config: Config, vm: NewVm, machine: Machine, vm_dir: Path
    ) -> tuple[Path, Path] | None:
        """Use, copy or move the chosen disk; (new place, old place) when it moved."""
        source = existing_disk(
            vm.existing_disk or "", config, vm.existing_mode, confined=vm.confined
        )
        if vm.confined and vm.existing_mode != "copy":
            rules.not_another_vms(source, disk_images.owners(self._store, source))
        fmt = disk_images.format_of(self._store, source)
        chain = disk_images.checked_chain(source, fmt, config, confined=vm.confined)
        path, moved = source, None
        if vm.existing_mode != "in_place":
            path = vm_dir / f"{vm.name}.{'qcow2' if fmt == 'qcow2' else 'raw'}"
            try:
                if vm.existing_mode == "move":
                    move_file(source, path)
                    moved = (path, source)
                else:
                    qemu_img.convert(source, fmt, path, fmt)
                    chain = []  # the copy holds every block of the chain
            except (qemu_img.QemuImgError, OSError) as exc:
                raise Failed("library.copy_failed", str(exc)) from exc
        self._attach(machine, vm.disk_bus, path, fmt, chain)
        for extra in vm.extra_disks:
            more = existing_disk(extra, config, "in_place", confined=vm.confined)
            if vm.confined:
                rules.not_another_vms(more, disk_images.owners(self._store, more))
            fmt = disk_images.format_of(self._store, more)
            chain = disk_images.checked_chain(more, fmt, config, confined=vm.confined)
            self._attach(machine, vm.disk_bus, more, fmt, chain)
        return moved

    def _attach(
        self, machine: Machine, bus: DiskBus, path: Path, fmt: str, chain: list[tuple[str, str]]
    ) -> None:
        target = free_target(bus, machine)
        machine.disks.append(Disk(target, bus, str(path), fmt, "disk", chain))

    # Clones

    def prepare_clone(
        self, config: Config, uuid: str, kind: CloneKind, name: str, folder: str, *, confined: bool
    ) -> Callable[[Task], dict[str, Any]]:
        vm_dir, folder = new_vm_dir(config, self._store, name, folder)
        source = self._store.get(uuid)
        not_running(self._runtime, uuid)
        if vm_dir.exists():
            raise Conflict("library.exists", f"{vm_dir} already exists")
        clone = deepcopy(source)
        clone.uuid, clone.name = str(uuid4()), name
        clone.snapshots, clone.current_snapshot, clone.autostart = [], None, False
        clone.metadata |= {"folder": folder, LIBRARY_KEY: noted_root(config)}
        for key in ("linked_to", "template"):  # what comes out is a plain VM
            clone.metadata.pop(key, None)
        if kind == "linked":
            clone.metadata["linked_to"] = uuid
        copies: list[tuple[Path, str, Disk, int]] = []
        for index, disk in enumerate(clone.drives("disk")):
            if disk.path is None:
                continue
            path, fmt = resolve(disk.path), disk.format
            if confined:
                rules.inside_library(path, config, f"{path} is outside the library")
            info = qemu_img.image_info(path, fmt)
            if info is None or not os.access(path, os.R_OK):
                raise Denied("clone.unreadable_disk", f"Cannot read {path}")
            chain = disk_images.checked_chain(path, fmt, config, confined=confined)
            disk.format = "qcow2" if kind == "linked" else fmt
            disk.backing = [(str(path), fmt), *chain] if kind == "linked" else []
            suffix = "" if index == 0 else f"-{index + 1}"
            disk.path = str(vm_dir / f"{name}{suffix}.{disk.format}")
            copies.append((path, fmt, disk, max(int(info.get("virtual-size", 0)), 1)))
        macs: dict[str, str] = {}
        for card in clone.nics:
            old, card.mac = card.mac, new_mac(self._store, clone)
            macs[old] = card.mac
        clone.boot = [(kind, macs.get(name, name)) for kind, name in clone.boot]
        if source.nvram is not None:
            clone.nvram = str(
                vm_dir / kept_state.variables_name(name, secure_boot=clone.secure_boot)
            )
        if source.tpm is not None:
            clone.tpm = str(vm_dir / kept_state.tpm_name(name))
        return lambda task: self._clone(task, source, clone, vm_dir, copies, kind)

    def _clone(
        self,
        task: Task,
        source: Machine,
        clone: Machine,
        vm_dir: Path,
        copies: list[tuple[Path, str, Disk, int]],
        kind: CloneKind,
    ) -> dict[str, Any]:
        total = sum(size for *_rest, size in copies) or 1
        done = 0
        task.leftovers.add_folder(vm_dir)
        vm_dir.mkdir()
        try:
            for path, fmt, disk, size in copies:
                dest = Path(disk.path or "")
                task.report(done / total * 0.95, dest.name)
                if kind == "linked":
                    qemu_img.create_overlay(dest, path, fmt)
                else:
                    start, share = done / total, size / total

                    def progress(
                        part: float, start: float = start, share: float = share, size: int = size
                    ) -> None:
                        task.measure("converting", int(part * size), size)
                        task.report((start + part * share) * 0.95)

                    qemu_img.convert_progress(path, fmt, dest, disk.format, progress)
                done += size
            if source.nvram and clone.nvram and Path(source.nvram).exists():
                kept_state.copy_variables(
                    Path(source.nvram), Path(clone.nvram), secure_boot=source.secure_boot
                )
            if source.tpm and clone.tpm and Path(source.tpm).exists():
                # Without its keys, a disk under BitLocker would not open.
                shutil.copyfile(source.tpm, clone.tpm)
            task.report(0.95, clone.name)
            self._store.add(clone)
        except qemu_img.QemuImgError as exc:
            shutil.rmtree(vm_dir, ignore_errors=True)
            raise Failed("clone.failed", str(exc)) from exc
        except BaseException:
            shutil.rmtree(vm_dir, ignore_errors=True)
            raise
        return {"uuid": clone.uuid, "name": clone.name, "warnings": []}

    # Export

    def prepare_export(
        self,
        uuid: str,
        dest: Path,
        *,
        live: bool = False,
        fmt: ExportFormat = "ova",
        keep: Keep | None = None,
    ) -> Callable[[Task], dict[str, Any]]:
        machine = self._store.get(uuid)
        running = self._runtime.active(uuid)
        if not running:
            not_running_elsewhere(self._runtime.sockets(uuid).control)
            self._runtime.not_suspended(uuid)
        if running and not live:
            not_running(self._runtime, uuid)
        sources, targets = [], []
        for disk in machine.drives("disk"):
            if disk.path is None:
                continue
            path = resolve(disk.path)
            info = qemu_img.image_info(path, disk.format)
            if info is None or not os.access(path, os.R_OK):
                raise Denied("clone.unreadable_disk", f"Cannot read {path}")
            sources.append(ova.Source(path, disk.format, int(info["virtual-size"])))
            targets.append(disk.target)
        ova.check_free(dest, fmt, sources)
        profile = PROFILES.get(machine.metadata.get("profile", ""), PROFILES["other"])

        def describe(disks: list[ovf.OvfDisk], kept: Kept | None) -> bytes:
            return ovf.build(
                ovf.OvfVm(
                    name=machine.name,
                    family=profile.family,
                    vcpus=machine.vcpus,
                    memory_mib=machine.memory_mib,
                    uefi=machine.nvram is not None,
                    secure_boot=machine.secure_boot,
                    disks=disks,
                    networks=[card.network for card in machine.nics],
                    notes=machine.notes,
                ),
                kept,
            )

        def job(task: Task) -> dict[str, Any]:
            if not running or not sources:
                return ova.write(task, machine.name, sources, describe, dest, fmt, keep)
            disks = [(t, s.path, s.capacity) for t, s in zip(targets, sources, strict=True)]
            with live_copy.copies(self._runtime, uuid, disks, task) as made:
                frozen = [
                    ova.Source(path, "qcow2", source.capacity)
                    for path, source in zip(made, sources, strict=True)
                ]
                return ova.write(task, machine.name, frozen, describe, dest, fmt, keep)

        return job


def _state_file(
    named: Callable[[str], str], vm: NewVm, vm_dir: Path, config: Config, *, in_place: bool
) -> Path:
    """Where the UEFI variables, or the TPM, of a new VM go.

    A disk used where it is may have brought its own, with its boot entries.
    Nothing is written beside someone else's files: outside the library, they
    go to the folder the VM would have had.
    """
    if not in_place or vm.existing_disk is None:
        return vm_dir / named(vm.name)
    disk = Path(vm.existing_disk)
    for name in (vm.name, disk.stem):
        candidate = disk.parent / named(name)
        if candidate.is_file() and kept_state.is_ours(candidate):
            return candidate
    folder = disk.parent if in_library(disk.parent, config) else vm_dir
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise Failed("vm.nvram_failed", str(exc)) from exc
    return folder / named(vm.name)
