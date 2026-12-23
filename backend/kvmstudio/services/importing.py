"""Making a VM of this computer from an appliance or a disk made elsewhere (F-85)."""

from __future__ import annotations

import contextlib
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..backend import Backend
from ..backend.profiles import DiskBus
from ..backend.types import NewVm, NicChoice
from ..config import Config
from ..errors import ApiException
from ..paths import library_root
from .library import check_folder
from .tasks import Task


@dataclass(frozen=True, slots=True)
class ImportChoices:
    name: str
    folder: str
    profile: str
    memory_mib: int
    vcpus: int
    uefi: bool
    secure_boot: bool
    disk_bus: DiskBus
    nics: list[NicChoice] = field(default_factory=list)


def prepare(
    backend: Backend, config: Config, path: Path, choices: ImportChoices
) -> Callable[[Task], dict[str, Any]]:
    """Check an import now; the returned job does it. The file is only read."""
    appliance = backend.storage.read_appliance(path)
    root = library_root(config)
    if root is None:
        raise ApiException(409, "library.no_location", "No VM location is configured")
    folder = check_folder(choices.folder)
    parent = root / folder if folder else root
    if not parent.is_dir():
        raise ApiException(404, "library.no_folder", f"{folder or root} does not exist")
    vm_dir = parent / choices.name
    if any(v.name == choices.name for v in backend.vms.summaries()):
        raise ApiException(409, "vm.exists", f"{choices.name} already exists")
    if vm_dir.exists():
        raise ApiException(409, "library.exists", f"{vm_dir} already exists")
    needed, free = sum(d.size for d in appliance.disks), shutil.disk_usage(parent).free
    if needed > free:
        raise ApiException(409, "import.no_space", f"{needed} bytes to copy, {free} bytes free")

    def job(task: Task) -> dict[str, Any]:
        task.source, task.destination = path.name, str(vm_dir)
        task.leftovers.add_folder(vm_dir)
        vm_dir.mkdir()
        uuid = None
        try:
            _verify(task)
            files = _convert(task)
            task.enter("creating")
            uuid = backend.creation.create(
                config,
                NewVm(
                    name=choices.name,
                    folder=folder,
                    profile=choices.profile,
                    iso=None,
                    existing_disk=str(files[0]),
                    extra_disks=[str(f) for f in files[1:]],
                    existing_mode="in_place",
                    disk_gib=0,
                    disk_bus=choices.disk_bus,
                    disk_format="qcow2",
                    preallocate=False,
                    memory_mib=choices.memory_mib,
                    vcpus=choices.vcpus,
                    nics=choices.nics,
                    uefi=choices.uefi,
                    secure_boot=choices.secure_boot,
                ),
            )
            if appliance.notes:
                backend.hardware.set_notes(uuid, appliance.notes)
        except BaseException:
            if uuid is not None:
                with contextlib.suppress(Exception):
                    backend.vms.undefine(uuid, delete_nvram=True)
            shutil.rmtree(vm_dir, ignore_errors=True)
            raise
        return {"uuid": uuid, "name": choices.name}

    def _verify(task: Task) -> None:
        listed = [d for d in appliance.disks if d.name in appliance.sums]
        total, done = sum(d.size for d in listed), 0

        def on_read(count: int) -> None:
            nonlocal done
            done += count
            task.measure("checking", done, total)
            task.report(0.2 * done / max(1, total), choices.name)

        for disk in listed:
            backend.storage.verify_foreign(disk, appliance.sums[disk.name], on_read)

    def _convert(task: Task) -> list[Path]:
        files: list[Path] = []
        total, done = sum(d.capacity for d in appliance.disks) or 1, 0
        for i, disk in enumerate(appliance.disks):
            dest = vm_dir / (f"{choices.name}-{i + 1}.qcow2" if i else f"{choices.name}.qcow2")
            files.append(dest)

            def tell(part: float, done: int = done, size: int = disk.capacity) -> None:
                task.measure("converting", int(part * size), size)
                task.report(0.2 + 0.77 * (done + part * size) / total, choices.name)

            tell(0)
            backend.storage.convert_foreign(disk, dest, tell)
            done += disk.capacity
        return files

    return job
