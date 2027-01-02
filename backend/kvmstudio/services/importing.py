"""Making a VM of this computer from an appliance or a disk made elsewhere (F-85)."""

from __future__ import annotations

import contextlib
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..backend import Backend
from ..backend.profiles import DiskBus
from ..backend.types import Appliance, NewVm, NicChoice, StateKind
from ..config import Config
from ..errors import ApiException
from ..paths import library_root
from .copies import NO_FIRMWARE, NO_TPM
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
    tpm: bool = False
    threads: int = 1


def addresses(backend: Backend) -> set[str]:
    """Those of the network cards of the VMs here: two never share one."""
    uuids = [vm.uuid for vm in backend.vms.summaries()]
    return {nic.mac.lower() for uuid in uuids for nic in backend.hardware.get(uuid).nics}


def warnings(backend: Backend, appliance: Appliance) -> list[str]:
    """What to know of a file before a VM is made of it."""
    kept = appliance.state.get("tpm")
    if kept is None:
        return appliance.warnings
    with tempfile.TemporaryDirectory(prefix="kvmstudio-import-") as folder:
        file = Path(folder) / "tpm"
        backend.storage.extract_foreign(kept, file)
        too_new = backend.vms.tpm_too_new(file)
    return [*appliance.warnings, *(["tpm_too_new"] if too_new else [])]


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
    macs = [nic.mac for nic in choices.nics if nic.mac]
    if len(set(macs)) < len(macs) or addresses(backend) & set(macs):
        raise ApiException(409, "import.mac_used", "a network card address is used already")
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
            task.leftovers.half_made(True)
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
                    threads=choices.threads,
                    nics=choices.nics,
                    uefi=choices.uefi,
                    secure_boot=choices.secure_boot,
                    tpm=choices.tpm,
                ),
            )
            if appliance.notes:
                backend.hardware.set_notes(uuid, appliance.notes)
            warnings = _bring_back(uuid)
        except BaseException:
            if uuid is not None:
                with contextlib.suppress(Exception):
                    backend.vms.undefine(uuid, delete_nvram=True)
            shutil.rmtree(vm_dir, ignore_errors=True)
            raise
        return {"uuid": uuid, "name": choices.name, "warnings": warnings}

    def _bring_back(uuid: str) -> list[str]:
        """The UEFI variables and the TPM of a backup; what could not be, for the person to know."""
        missing = []
        if choices.uefi and not _given("firmware", backend.vms.set_firmware_variables, uuid):
            missing.append(NO_FIRMWARE)
        if choices.tpm and not _given("tpm", backend.vms.set_tpm_state, uuid):
            missing.append(NO_TPM)
        return missing

    def _given(kind: StateKind, give: Callable[[str, Path], bool], uuid: str) -> bool:
        """True without anything to give: nothing was promised."""
        kept = appliance.state.get(kind)
        if kept is None:
            return True
        file = vm_dir / f".{kind}"
        try:
            backend.storage.extract_foreign(kept, file)
            return give(uuid, file)
        finally:
            file.unlink(missing_ok=True)

    def _verify(task: Task) -> None:
        held = [*appliance.disks, *appliance.state.values()]
        listed = [d for d in held if d.name in appliance.sums]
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
