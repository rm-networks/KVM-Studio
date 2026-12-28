"""Snapshots: internal ones, inside the qcow2 disks and the UEFI variables.

A powered off VM keeps its disks. A running one also keeps its memory. The
definition of the VM is kept as well: going back to a snapshot gives back the
hardware it had, which the saved memory could not do without.

A VM suspended when KVM Studio closes is such a snapshot too, which nobody sees:
the next start goes back to it, then deletes it.
"""

from __future__ import annotations

import contextlib
import re
import time
from pathlib import Path
from typing import Any

from ...services.tasks import Cancelled, Task
from ..common import lost as lost_snapshots
from ..common import qemu_img
from ..errors import BackendError, Conflict, Failed, Invalid, NotFound
from ..types import MAX_DESCRIPTION, Limits, LostSnapshot, Snapshot
from . import command, kept_state
from .runtime import Live, Runtime
from .store import Machine, SavedSnapshot, Store, from_json, to_json
from .usb import connected_to
from .vms import Vms

# No snapshot of a person is called so: NAME_RE refuses it.
SUSPENDED = ".suspended"
NAME_RE = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}$")


def _images(machine: Machine) -> list[Path]:
    """Every file a snapshot is written to."""
    files = [Path(d.path) for d in machine.drives("disk") if d.path]
    if machine.nvram and not machine.secure_boot and Path(machine.nvram).exists():
        files.append(Path(machine.nvram))
    return files


def _there(file: str | None, machine: Machine) -> str | None:
    """A file of a snapshot, in the folder the VM has now."""
    beside = machine.nvram or machine.tpm
    beside = beside or next((d.path for d in machine.drives("disk") if d.path), None)
    return str(Path(beside).parent / Path(file).name) if file and beside else file


def _find(machine: Machine, name: str) -> SavedSnapshot:
    for snapshot in machine.snapshots:
        if snapshot.name == name:
            return snapshot
    raise NotFound("snapshot.not_found", f"no snapshot {name}")


def _definition(machine: Machine) -> dict[str, Any]:
    """The VM as a snapshot keeps it: without the others."""
    kept = to_json(machine)
    for key in ("snapshots", "current_snapshot", "suspended"):
        kept.pop(key)
    return kept


class Snapshots:
    def __init__(self, store: Store, runtime: Runtime, vms: Vms) -> None:
        self._store = store
        self._runtime = runtime
        self._vms = vms
        vms.suspension = self

    def all(self, uuid: str) -> list[Snapshot]:
        machine = self._store.get(uuid)
        sizes = lost_snapshots.memory_sizes(_images(machine)) if machine.snapshots else {}
        found = [
            Snapshot(s.name, s.description, s.created, s.state, s.parent,
                     s.name == machine.current_snapshot, s.label, sizes.get(s.name))
            for s in machine.snapshots
        ]  # fmt: skip
        return sorted(found, key=lambda s: (s.created, s.name))

    def limits(self, uuid: str) -> Limits:
        machine = self._store.get(uuid)
        return Limits(
            running=self._runtime.active(uuid),
            raw_disks=[d.target for d in machine.drives("disk") if d.format != "qcow2"],
            raw_nvram=False,
            tpm=False,
            free=lost_snapshots.free_beside(_images(machine)),
            memory=machine.memory_mib * 1024**2 if self._runtime.active(uuid) else 0,
        )

    def _no_linked_clones(self, uuid: str) -> None:
        if clones := self._vms.linked_clones(uuid):
            raise Conflict(
                "snapshot.linked_clones",
                "Linked clones use this VM's disks, which must not change: " + ", ".join(clones),
            )

    def check_new(self, uuid: str, name: str, description: str, memory: bool) -> str:
        name = name.strip()
        if not NAME_RE.match(name):
            raise Invalid("snapshot.bad_name", f"invalid snapshot name: {name!r}")
        if len(description) > MAX_DESCRIPTION:
            raise Invalid("snapshot.bad_description", "The description is too long")
        if self._runtime.active(uuid) and not memory:
            raise Conflict("snapshot.memory_required", "A running VM is only kept with its memory")
        self._runtime.not_suspended(uuid)
        self._check_can_keep(uuid)
        if name in {s.name for s in self._store.get(uuid).snapshots}:
            raise Conflict("snapshot.exists", f"{name} already exists")
        return name

    def _check_can_keep(self, uuid: str) -> None:
        self._no_linked_clones(uuid)
        if self.limits(uuid).raw_disks:
            raise Conflict("snapshot.raw_disk", "Only qcow2 disks keep snapshots")
        if self._runtime.active(uuid) and connected_to(self._runtime, uuid):
            raise Conflict("snapshot.usb_connected", "Disconnect its USB devices first")
        if not _images(self._store.get(uuid)):
            raise Conflict("snapshot.no_disk", "The virtual machine has no disk")

    def take(
        self, uuid: str, name: str, description: str, task: Task | None = None
    ) -> dict[str, Any]:
        live = self._runtime.live(uuid)
        if live is not None:
            state = self._runtime.state(uuid)
            machine = live.machine
            self._take_running(live, name, going=state == "running")
        else:
            state = "shutoff"
            machine = self._store.get(uuid)
            self._take_off(machine, name)
        kept = _definition(machine)
        with self._store.edit(uuid) as edited:
            edited.snapshots.append(
                SavedSnapshot(
                    name, description, int(time.time()), state, edited.current_snapshot, kept
                )
            )
            edited.current_snapshot = name
        if task is not None and task.cancel.is_set():
            self.delete(uuid, name)
            raise Cancelled
        return {"name": name}

    def _take_running(self, live: Live, name: str, *, going: bool) -> None:
        """Stopped meanwhile: the files kept beside belong to the same moment."""
        uuid = live.machine.uuid
        # Held from the start: to stop, QEMU first writes what the disks still wait for.
        with live.qmp.held():
            try:
                if going:
                    self._runtime.execute(uuid, "stop")
                self._save(live.machine, name)
            finally:
                if going and self._runtime.active(uuid):
                    self._runtime.execute(uuid, "cont")

    def _save(self, machine: Machine, name: str) -> None:
        """The disks and the memory of a VM that stands still."""
        self._job(machine.uuid, "snapshot-save", name, machine)
        try:
            kept_state.keep(machine, name)
        except OSError as exc:
            self._job(machine.uuid, "snapshot-delete", name, machine)
            kept_state.drop(machine, name)
            raise Failed("snapshot.failed", str(exc)) from exc

    def suspend(self, uuid: str) -> None:
        """Save the memory of a running VM and end it; resume() gives it back."""
        live = self._runtime.live(uuid)
        if live is None:
            return
        self._check_can_keep(uuid)
        state = self._runtime.state(uuid)
        with live.qmp.held():
            try:
                if state == "running":
                    self._runtime.execute(uuid, "stop")
                self._save(live.machine, SUSPENDED)
            except BackendError:
                if state == "running" and self._runtime.active(uuid):
                    self._runtime.execute(uuid, "cont")
                raise
        kept = SavedSnapshot(
            SUSPENDED, "", int(time.time()), state, None, _definition(live.machine)
        )
        # Ended first: a memory older than the disks would destroy them. Cut in between,
        # the VM only starts as after a power cut.
        self._runtime.stop(uuid)
        with self._store.edit(uuid) as machine:
            machine.suspended = kept

    def resume(self, machine: Machine) -> None:
        saved, uuid = machine.suspended, machine.uuid
        if saved is None:
            return
        back = self._restored(machine, saved)
        try:
            kept_state.give_back(back, SUSPENDED)
        except OSError as exc:
            raise Failed("vm.resume_failed", str(exc)) from exc
        self._runtime.start(back, paused=True)
        try:
            self._job(uuid, "snapshot-load", SUSPENDED, back)
        except Failed as exc:
            self._runtime.stop(uuid)
            self._forget_suspended(uuid)
            raise Failed("vm.resume_failed", exc.detail) from exc
        # Before it goes on: from now on this memory is older than the disks.
        self._forget_suspended(uuid)
        if saved.state != "paused":
            self._runtime.execute(uuid, "cont")

    def _forget_suspended(self, uuid: str) -> None:
        with self._store.edit(uuid) as machine:
            machine.suspended = None
        with contextlib.suppress(BackendError, qemu_img.QemuImgError):
            self._drop(uuid, SUSPENDED)

    def _drop(self, uuid: str, name: str) -> None:
        """Take a snapshot out of the files of the VM."""
        live = self._runtime.live(uuid)
        machine = live.machine if live is not None else self._store.get(uuid)
        if live is not None:
            self._job(uuid, "snapshot-delete", name, machine)
        else:
            for path in _images(machine):
                if name in qemu_img.snapshot_names(path):
                    qemu_img.snapshot(path, "delete", name)
        kept_state.drop(machine, name)

    def _take_off(self, machine: Machine, name: str) -> None:
        done: list[Path] = []
        try:
            for path in _images(machine):
                qemu_img.snapshot(path, "create", name)
                done.append(path)
            kept_state.keep(machine, name)
        except (qemu_img.QemuImgError, OSError) as exc:
            for path in done:  # all the disks or none
                qemu_img.snapshot(path, "delete", name)
            kept_state.drop(machine, name)
            raise Failed("snapshot.failed", str(exc)) from exc

    def _job(self, uuid: str, kind: str, name: str, machine: Machine) -> None:
        """A snapshot job of the running QEMU, waited for."""
        live = self._runtime.live(uuid)
        with live.qmp.held() if live is not None else contextlib.nullcontext():
            self._run_job(uuid, kind, name, machine)

    def _run_job(self, uuid: str, kind: str, name: str, machine: Machine) -> None:
        nodes = [command.node_name(d.target) for d in machine.drives("disk") if d.path]
        if machine.nvram and not machine.secure_boot:
            nodes.append(command.VARIABLES)
        job = f"{kind}-{time.monotonic_ns()}"
        arguments: dict[str, Any] = {"job-id": job, "tag": name, "devices": nodes}
        if kind != "snapshot-delete":
            arguments["vmstate"] = nodes[0]
        self._runtime.execute(uuid, kind, **arguments)
        while True:
            found = next(j for j in self._runtime.execute(uuid, "query-jobs") if j["id"] == job)
            if found["status"] == "concluded":
                break
            time.sleep(0.1)
        self._runtime.execute(uuid, "job-dismiss", id=job)
        if "error" in found:
            if "virtual machines of its own" in str(found["error"]):
                raise Conflict("snapshot.nested", str(found["error"]))
            raise Failed("snapshot.failed", str(found["error"]))

    def revert(self, uuid: str, name: str) -> None:
        self._no_linked_clones(uuid)
        machine = self._store.get(uuid)
        snapshot = _find(machine, name)
        with_memory = snapshot.state != "shutoff"
        self._runtime.stop(uuid)
        if machine.suspended is not None:
            self._forget_suspended(uuid)
        back = self._restored(machine, snapshot)
        try:
            # With the memory, QEMU puts the disks back itself.
            for path in [] if with_memory else _images(back):
                if name in qemu_img.snapshot_names(path):
                    qemu_img.snapshot(path, "apply", name)
            kept_state.give_back(back, name)
        except (qemu_img.QemuImgError, OSError) as exc:
            raise Failed("snapshot.failed", str(exc)) from exc
        settled = back.settled()
        with self._store.edit(uuid) as edited:
            for field in Machine.__dataclass_fields__:
                setattr(edited, field, getattr(settled, field))
            edited.current_snapshot = name
            edited.suspended = None
        if with_memory:
            self._runtime.start(back, paused=True)
            try:
                self._job(uuid, "snapshot-load", name, back)
                if snapshot.state != "paused":
                    self._runtime.execute(uuid, "cont")
            except Failed:
                self._runtime.stop(uuid)
                raise

    def _restored(self, machine: Machine, snapshot: SavedSnapshot) -> Machine:
        """The VM as it was, with what does not belong to the past: its name and place."""
        back = from_json(snapshot.machine)
        back.name, back.notes = machine.name, machine.notes
        back.metadata, back.autostart = machine.metadata, machine.autostart
        back.snapshots = machine.snapshots
        back.nvram = _there(back.nvram, machine)
        back.tpm = _there(back.tpm, machine)
        # A folder moved since: the disks are where the VM has them now.
        now = {d.target: d for d in machine.disks}
        for disk in back.drives("disk"):
            if disk.target in now:
                disk.path, disk.backing = now[disk.target].path, now[disk.target].backing
        return back

    def delete(self, uuid: str, name: str) -> None:
        self._no_linked_clones(uuid)
        machine = self._store.get(uuid)
        gone = _find(machine, name)
        try:
            self._drop(uuid, name)
        except qemu_img.QemuImgError as exc:
            raise Failed("snapshot.failed", str(exc)) from exc
        kept_state.drop(from_json(gone.machine), name)
        kept_state.drop(machine, name)
        with self._store.edit(uuid) as edited:
            edited.snapshots = [s for s in edited.snapshots if s.name != name]
            for child in edited.snapshots:
                if child.parent == name:
                    child.parent = gone.parent
            if edited.current_snapshot == name:
                edited.current_snapshot = gone.parent

    def describe(self, uuid: str, name: str, label: str, description: str) -> None:
        with self._store.edit(uuid) as edited:
            snapshot = _find(edited, name)
            snapshot.label, snapshot.description = label, description

    def lost(self, uuid: str) -> list[LostSnapshot]:
        machine = self._store.get(uuid)
        qcow2 = [p for p in _images(machine) if p.suffix.lower() not in (".raw", ".img")]
        return lost_snapshots.find(qcow2, {SUSPENDED, *(s.name for s in machine.snapshots)})

    def delete_lost(self, uuid: str, name: str) -> None:
        self._no_linked_clones(uuid)
        if self._runtime.active(uuid):
            raise Conflict("vm.not_shut_off", "Power the virtual machine off first")
        lost_snapshots.delete(self.lost(uuid), name)
