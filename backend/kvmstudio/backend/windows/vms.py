"""VMs as the core sees them, and the changes the library makes to them."""

from __future__ import annotations

import contextlib
from collections.abc import Mapping
from pathlib import Path
from typing import Protocol

from ...paths import rebased, resolve
from ..common import qemu_img
from ..errors import BackendError, Conflict
from ..types import CloseAction, DirectBoot, DiskRef, DomainSummary, PowerAction, VmFiles, VmRecord
from . import kept_state
from .runtime import Runtime
from .store import Disk, Machine, Store


def disk_ref(disk: Disk) -> DiskRef:
    return DiskRef(
        device=disk.device,
        source_type="file",
        path=disk.path,
        target=disk.target,
        readonly=disk.device == "cdrom",
        backing_paths=tuple(path for path, _fmt in disk.backing),
        format=disk.format,
    )


def not_running(runtime: Runtime, uuid: str) -> None:
    if runtime.active(uuid):
        raise Conflict("vm.not_shut_off", "Power the virtual machine off first")
    runtime.not_suspended(uuid)


class Suspension(Protocol):
    """What keeps the memory of a VM while it is off (see snapshots.py)."""

    def suspend(self, uuid: str) -> None: ...

    def resume(self, machine: Machine) -> None: ...


class Vms:
    def __init__(self, store: Store, runtime: Runtime) -> None:
        self._store = store
        self._runtime = runtime
        self.suspension: Suspension | None = None

    def _summary(self, machine: Machine) -> DomainSummary:
        live = self._runtime.live(machine.uuid)
        shown = live.machine if live is not None else machine
        return DomainSummary(
            uuid=machine.uuid,
            name=machine.name,
            state=self._runtime.state(machine.uuid),
            vcpus=shown.vcpus,
            memory_mib=shown.memory_mib,
            persistent=True,
        )

    def _seen(self, machine: Machine, live: bool) -> Machine:
        running = self._runtime.live(machine.uuid) if live else None
        return running.machine if running is not None else machine

    def _record(self, machine: Machine, live: bool) -> VmRecord:
        seen = self._seen(machine, live)
        return VmRecord(
            uuid=machine.uuid,
            name=machine.name,
            active=self._runtime.active(machine.uuid),
            disks=tuple(disk_ref(d) for d in seen.disks),
            nvram=seen.nvram,
            tpm=seen.tpm,
            metadata=dict(machine.metadata),
            summary=self._summary(machine),
            notes=machine.notes,
        )

    def summaries(self) -> list[DomainSummary]:
        return [self._summary(m) for m in self._store.all()]

    def files(self, *, live: bool = False) -> list[VmFiles]:
        return list(self.records(live=live))

    def records(self, *, live: bool = False) -> list[VmRecord]:
        return [self._record(m, live) for m in self._store.all()]

    def record(self, uuid: str, *, live: bool = False) -> VmRecord:
        return self._record(self._store.get(uuid), live)

    def set_metadata(self, uuid: str, **values: str) -> None:
        with self._store.edit(uuid) as machine:
            for key, value in values.items():
                if value:
                    machine.metadata[key] = value
                elif key == "folder":
                    machine.metadata[key] = ""  # the top level is a folder too
                else:
                    machine.metadata.pop(key, None)

    def rebase_files(self, uuid: str, old_dir: Path, new_dir: Path) -> None:
        with self._store.edit(uuid) as machine:
            for disk in machine.disks:
                if disk.path:
                    disk.path = rebased(disk.path, old_dir, new_dir)
                disk.backing = [(rebased(p, old_dir, new_dir), fmt) for p, fmt in disk.backing]
            if machine.nvram:
                machine.nvram = rebased(machine.nvram, old_dir, new_dir)
            if machine.tpm:
                machine.tpm = rebased(machine.tpm, old_dir, new_dir)

    def repoint_disks(self, uuid: str, moves: Mapping[str, str]) -> None:
        with self._store.edit(uuid) as machine:
            for disk in machine.disks:
                if disk.path is not None and disk.path in moves:
                    disk.path = moves[disk.path]

    def adopt_copies(self, uuid: str, copies: Mapping[str, str]) -> None:
        with self._store.edit(uuid) as machine:
            for disk in machine.disks:
                if disk.path is not None and disk.path in copies:
                    disk.path = copies[disk.path]
                    disk.format = qemu_img.format_from_name(disk.path)
                    disk.backing = []

    def stop_copies(self, folder: Path) -> None:
        """They end when this KVM Studio finds the VM again: see runtime."""

    def undefine(self, uuid: str, *, delete_nvram: bool) -> None:
        machine = self._store.get(uuid)
        if self._runtime.active(uuid):
            raise Conflict("libvirt.invalid_state", "The virtual machine is running")
        self._store.remove(uuid)
        self._runtime.forget(uuid)
        if delete_nvram:
            kept_state.remove(machine)

    def snapshot_count(self, uuid: str) -> int:
        return len(self._store.get(uuid).snapshots)

    def linked_clones(self, uuid: str) -> list[str]:
        own = {str(resolve(d.path)) for d in self._store.get(uuid).drives("disk") if d.path}
        clones = []
        for other in self._store.all():
            if other.uuid == uuid:
                continue
            bases = {str(resolve(path)) for disk in other.disks for path, _fmt in disk.backing}
            if other.metadata.get("linked_to") == uuid or own & bases:
                clones.append(other.name)
        return sorted(clones)

    def firmware_variables(self, uuid: str, dest: Path) -> bool | None:
        return kept_state.export_variables(self._store.get(uuid), dest)

    def set_firmware_variables(self, uuid: str, source: Path) -> bool:
        return kept_state.import_variables(self._store.get(uuid), source)

    def tpm_state(self, uuid: str, dest: Path) -> bool | None:
        return kept_state.export_tpm(self._store.get(uuid), dest)

    def set_tpm_state(self, uuid: str, source: Path) -> bool:
        return kept_state.import_tpm(self._store.get(uuid), source)

    def tpm_too_new(self, source: Path) -> bool:
        return False  # the one of KVM Studio is as new as those of Linux

    def set_template(self, uuid: str, template: bool) -> None:
        not_running(self._runtime, uuid)
        with self._store.edit(uuid) as machine:
            if template and machine.snapshots:
                raise Conflict("template.has_snapshots", "The virtual machine has snapshots")
            machine.metadata["template"] = "yes" if template else "no"
            if template:
                machine.autostart = False
            paths = [Path(d.path) for d in machine.drives("disk") if d.path]
        for path in paths:
            with contextlib.suppress(OSError):
                mode = path.stat().st_mode
                path.chmod(mode & ~0o222 if template else mode | 0o200)

    def first_start(self, uuid: str, boot: DirectBoot) -> None:
        self._runtime.start(self._store.get(uuid), boot=boot)

    def press_enter(self, uuid: str) -> None:
        self._runtime.execute(uuid, "send-key", keys=[{"type": "qcode", "data": "ret"}])

    def ended_by_itself(self, uuid: str) -> bool:
        return not self._runtime.active(uuid) and not self._runtime.stopped(uuid)

    def power(self, uuid: str, action: PowerAction) -> None:
        if action == "start" and self.suspension and not self._runtime.active(uuid):
            machine = self._store.get(uuid)
            if machine.suspended is not None:
                self.suspension.resume(machine)
                return
        self._runtime.power(uuid, action)

    def rename(self, uuid: str, name: str) -> None:
        with self._store.edit(uuid) as machine:
            if self._runtime.active(uuid):
                raise Conflict("libvirt.invalid_state", "The virtual machine is running")
            self._store.check_name(name, uuid)
            machine.name = name

    def running(self) -> list[tuple[str, str]]:
        return [(v.machine.uuid, v.machine.name) for v in self._runtime.running()]

    def stop_running(self, action: CloseAction) -> list[tuple[str, BackendError | None]]:
        result: list[tuple[str, BackendError | None]] = []
        for uuid, name in self.running():
            failure: BackendError | None = None
            try:
                if action != "suspend":
                    self._runtime.power(uuid, action)
                elif self.suspension is not None:
                    self.suspension.suspend(uuid)
            except BackendError as exc:
                failure = exc
            result.append((name, failure))
        return result
