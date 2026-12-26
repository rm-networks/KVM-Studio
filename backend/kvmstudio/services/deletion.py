"""Deleting a VM: work out exactly which files may go, then do only that.

Rules (spec 6.1.1): a file is deleted only if it sits inside the KVM Studio
library root, is not an ISO, is not used by another domain (directly or as a
backing file) and is not part of this VM's own backing chain.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from ..backend import Backend
from ..backend.types import KeepReason, KeptFile, VmFiles, VmRecord
from ..config import Config
from ..errors import ApiException
from ..paths import in_iso_library, in_library, library_root, resolve
from .templates import is_template


@dataclass(slots=True)
class DeletionPlan:
    delete: list[str] = field(default_factory=list)
    keep: list[KeptFile] = field(default_factory=list)
    delete_nvram: bool = False


@dataclass(slots=True)
class DeletionReport:
    deleted: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)


def _snapshot(backend: Backend, uuid: str) -> tuple[VmRecord, list[VmFiles]]:
    """The VM and every other one, as they run now."""
    record = backend.vms.record(uuid, live=True)
    others = [r for r in backend.vms.files(live=True) if r.uuid != uuid]
    return record, others


def used_elsewhere(
    backend: Backend, others: list[VmFiles], config: Config, own: set[str]
) -> set[str]:
    """Every file another domain needs: its disks, their backing chains, its NVRAM."""
    storage = backend.storage
    used: set[str] = set()
    for other in others:
        for disk in other.disks:
            if disk.path:
                used.add(str(resolve(disk.path)))
                if chain := storage.backing_files(Path(disk.path), disk.format):
                    used.update(chain)
            used.update(str(resolve(p)) for p in disk.backing_paths)
        used.update(str(resolve(f)) for f in (other.nvram, other.tpm) if f)
    # Images inside the library that are not ours may be overlays of our files.
    root = library_root(config)
    if root is not None and root.is_dir():
        for image in root.rglob("*"):
            fmt = storage.format_from_name(image)
            if str(image.resolve()) in own or not image.is_file() or fmt != "qcow2":
                continue
            used.update(storage.backing_files(image, fmt) or [])
    return used


def _no_linked_clones(backend: Backend, uuid: str) -> None:
    """Deleting the files of a VM would break the clones whose disks are overlays of them."""
    if clones := backend.vms.linked_clones(uuid):
        raise ApiException(
            409, "vm.has_linked_clones", "Linked clones depend on it: " + ", ".join(clones)
        )


def plan_deletion(backend: Backend, uuid: str, config: Config) -> DeletionPlan:
    _no_linked_clones(backend, uuid)
    record, others = _snapshot(backend, uuid)
    return plan_files(backend, record, others, config)


def plan_files(
    backend: Backend, record: VmFiles, others: list[VmFiles], config: Config
) -> DeletionPlan:
    plan = DeletionPlan()
    disks = record.disks
    own = {str(resolve(d.path)) for d in disks if d.path}
    used = used_elsewhere(backend, others, config, own)
    has_library = library_root(config) is not None
    seen: set[str] = set()

    def keep(path: str, reason: KeepReason) -> None:
        if path not in seen:
            seen.add(path)
            plan.keep.append(KeptFile(path, reason))

    for disk in disks:
        if not disk.path:
            continue
        path = str(resolve(disk.path)) if disk.source_type == "file" else disk.path
        if disk.source_type != "file":
            keep(path, "not_a_file")
        elif disk.device == "cdrom" or in_iso_library(path, config):
            keep(path, "iso")
        elif not has_library:
            keep(path, "no_library")
        elif not in_library(path, config):
            keep(path, "outside_library")
        elif path in used:
            keep(path, "shared")
        elif path not in seen:
            seen.add(path)
            plan.delete.append(path)
        if disk.source_type == "file":
            chain = backend.storage.backing_files(Path(path), disk.format) or disk.backing_paths
            for backing in chain:
                keep(str(resolve(backing)), "backing")

    for file in (record.nvram, record.tpm):
        if not file:
            continue
        path = str(resolve(file))
        if not in_library(path, config):
            keep(path, "no_library" if not has_library else "outside_library")
        elif path in used:
            keep(path, "shared")
        else:
            plan.delete.append(path)
            plan.delete_nvram = True
    return plan


def delete_vm(
    backend: Backend, uuid: str, config: Config, *, delete_files: bool
) -> tuple[DeletionPlan, DeletionReport]:
    record, others = _snapshot(backend, uuid)
    if record.summary.state != "shutoff":
        raise ApiException(409, "vm.not_shut_off", "Power the virtual machine off first")
    template = is_template(record.metadata)
    if delete_files or template:
        _no_linked_clones(backend, uuid)
    plan = plan_files(backend, record, others, config) if delete_files else DeletionPlan()
    if template and not delete_files:
        # The disks stay: writable again, for the VM they may be given to.
        backend.vms.set_template(uuid, False)
    backend.vms.undefine(uuid, delete_nvram=plan.delete_nvram)

    report = DeletionReport()
    for path in plan.delete:
        # Checked again right before the unlink, on the resolved path.
        if not in_library(path, config):
            report.failed.append(path)
            continue
        try:
            os.remove(path)
            report.deleted.append(path)
        except FileNotFoundError:
            report.deleted.append(path)  # already gone (libvirt removes the NVRAM itself)
        except OSError:
            report.failed.append(path)
    return plan, report
