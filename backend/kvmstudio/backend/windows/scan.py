"""Virtual machines found under a folder: groups of qcow2 disks."""

from __future__ import annotations

from pathlib import Path

from ...config import Config
from ...errors import ApiException
from ...paths import library_root, resolve
from ...services.library import create_folder
from ..common import found_files, qemu_img
from ..errors import BackendError
from ..profiles import PROFILES
from ..types import FoundVm, NewVm, ScanChoice, ScanMode, ScanOutcome
from .creation import Creation
from .networks import Networks
from .store import Store


class Scan:
    def __init__(self, store: Store, creation: Creation, networks: Networks) -> None:
        self._store = store
        self._creation = creation
        self._networks = networks

    def found(self, top: str) -> list[FoundVm]:
        root = found_files.checked_top(top)
        used = {resolve(d.path): m.name for m in self._store.all() for d in m.disks if d.path}
        result = []
        for here, names in found_files.walk(root):
            disks = [
                str(here / n)
                for n in names
                if n.lower().endswith(".qcow2") and not n.startswith(".")
            ]
            if not disks:
                continue
            folder, name = found_files.place(root, here)
            result.append(
                FoundVm(
                    id=str(here),
                    name=name or Path(disks[0]).stem,
                    folder=folder,
                    disks=disks,
                    known=next((used[resolve(d)] for d in disks if resolve(d) in used), None),
                    uefi=qemu_img.has_gpt(Path(disks[0]), "qcow2"),
                )
            )
        return result

    def _picked(self, top: str, choices: list[ScanChoice]) -> list[tuple[FoundVm, ScanMode]]:
        by_id = {f.id: f for f in self.found(top)}
        picked = []
        for choice in choices:
            item = by_id.get(choice.id)
            if item is None:
                raise ApiException(404, "scan.gone", f"{choice.id} is no longer there")
            if item.known is not None:
                raise ApiException(409, "scan.known", f"{item.name} is already in the library")
            picked.append((item, choice.mode))
        return picked

    def plan(self, config: Config, top: str, choices: list[ScanChoice]) -> list[tuple[str, str]]:
        return [
            (disk, str(found_files.target_dir(config, item) / Path(disk).name))
            for item, mode in self._picked(top, choices)
            if mode != "keep"
            for disk in item.disks
        ]

    def import_found(self, config: Config, top: str, choices: list[ScanChoice]) -> ScanOutcome:
        outcome = ScanOutcome()
        for item, mode in self._picked(top, choices):
            try:
                self._store.check_name(item.name)
                root = library_root(config)
                if item.folder and root is not None and not (root / item.folder).is_dir():
                    create_folder(config, item.folder)
                formats = ["qcow2"] * len(item.disks)
                self._define(config, item, found_files.bring_in(item, formats, mode, config))
            except BackendError as exc:
                outcome.failed.append((item.name, exc.detail))
            else:
                outcome.imported.append(item.name)
        return outcome

    def _define(self, config: Config, item: FoundVm, disks: list[str]) -> None:
        profile = PROFILES["other"]
        self._creation.create(
            config,
            NewVm(
                name=item.name,
                folder=item.folder,
                profile=profile.id,
                iso=None,
                existing_disk=disks[0],
                extra_disks=disks[1:],
                disk_gib=0,
                nics=found_files.first_nic(self._networks.all(), profile.nic_model),
                disk_bus=profile.disk_bus,
                disk_format="qcow2",
                preallocate=False,
                memory_mib=profile.memory_mib,
                vcpus=profile.vcpus,
                uefi=item.uefi,
            ),
        )
