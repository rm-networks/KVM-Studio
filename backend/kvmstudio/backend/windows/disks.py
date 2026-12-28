"""Hard disks of a VM: size, expand, add and remove."""

from __future__ import annotations

from pathlib import Path

from ... import rules
from ...config import Config
from ...paths import in_library, library_root, resolve
from ...services.library import placement
from ..common import qemu_img
from ..common.disk_files import existing_disk
from ..errors import BackendError, Conflict, Failed, Invalid, NotFound
from ..profiles import DiskBus
from ..types import MAX_GIB, AddedDisk, DiskSize
from . import command, disk_images
from .creation import free_target
from .hardware import free_port, unplug_device
from .runtime import Live, Runtime
from .store import Disk, Machine, Store, from_json
from .vms import Vms

GIB = 1024**3
ADD_BUSES: tuple[DiskBus, ...] = ("virtio", "sata", "scsi")


def _find(machine: Machine, target: str) -> Disk:
    for disk in machine.drives("disk"):
        if disk.target == target and disk.path:
            return disk
    raise NotFound("disk.not_found", f"no disk {target} backed by a file")


class Disks:
    def __init__(self, store: Store, runtime: Runtime, vms: Vms) -> None:
        self._store = store
        self._runtime = runtime
        self._vms = vms

    def size(self, config: Config, uuid: str, target: str) -> DiskSize:
        disk = _find(self._store.get(uuid), target)
        path = Path(disk.path or "")
        info = qemu_img.image_info(path, disk.format) or {}
        return DiskSize(
            target=target,
            path=str(path),
            capacity=int(info.get("virtual-size", 0)),
            allocation=int(info.get("actual-size", 0)),
            expandable=in_library(path, config),
            deletable=self._deletable(config, uuid, path),
        )

    def _deletable(self, config: Config, uuid: str, path: Path) -> bool:
        return (
            in_library(path, config)
            and disk_images.owners(self._store, path) <= {uuid}
            and not self._vms.linked_clones(uuid)
        )

    def expand(self, config: Config, uuid: str, target: str, gib: int) -> DiskSize:
        disk = _find(self._store.get(uuid), target)
        path = Path(disk.path or "")
        rules.inside_library(path, config, f"{path} is outside the KVM-Studio folder")
        if clones := self._vms.linked_clones(uuid):
            raise Conflict(
                "disk.linked_clones", "Linked clones are built on this disk: " + ", ".join(clones)
            )
        current = self.size(config, uuid, target).capacity
        if not 0 < gib <= MAX_GIB or gib * GIB <= current:
            raise Invalid(
                "disk.not_larger", f"the new size must be larger than {current / GIB:.1f} GB"
            )
        try:
            if self._runtime.active(uuid):
                arguments = {"node-name": command.node_name(target), "size": gib * GIB}
                self._runtime.execute(uuid, "block_resize", **arguments)
            else:
                self._runtime.not_suspended(uuid)
                qemu_img.resize(path, disk.format, gib * GIB)
        except (qemu_img.QemuImgError, Failed) as exc:
            raise Conflict("disk.resize_failed", str(exc)) from exc
        return self.size(config, uuid, target)

    def default_dir(self, config: Config, uuid: str) -> Path:
        records = self._vms.files()
        record = next((r for r in records if r.uuid == uuid), None)
        if record is None:
            raise NotFound("libvirt.no_domain", f"no virtual machine {uuid}")
        place = placement(record, config, [r for r in records if r.uuid != uuid])
        if place.vm_dir is not None:
            return place.vm_dir
        root = library_root(config)
        if root is None:
            raise Conflict("library.no_location", "No folder for virtual machines is set")
        return root / place.folder / record.name if place.folder else root / record.name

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
        if bus not in ADD_BUSES:
            raise Invalid("vm.bad_bus", f"{bus} disks cannot be added")
        created: Path | None = None
        chain: list[tuple[str, str]] = []
        if existing is not None:
            path = existing_disk(existing, config, "in_place", confined=confined)
            if confined:
                rules.not_another_vms(path, disk_images.owners(self._store, path), uuid)
            fmt = disk_images.format_of(self._store, path)
            chain = disk_images.checked_chain(path, fmt, config, confined=confined)
        else:
            if not 0 < size_gib <= MAX_GIB:
                raise Invalid("disk.bad_size", f"size between 1 and {MAX_GIB} GB")
            path = created = self._new_file(config, uuid, fmt, size_gib)
        try:
            with self._store.edit(uuid) as machine:
                live = self._runtime.live(uuid)
                target = free_target(bus, machine, *([live.machine] if live else []))
                disk = Disk(target, bus, str(path), fmt, "disk", chain)
                if live is not None:
                    self._plug(live, disk)
                machine.disks.append(disk)
        except BaseException:
            if created is not None:
                created.unlink(missing_ok=True)
            raise
        return AddedDisk(target, str(path))

    def _new_file(self, config: Config, uuid: str, fmt: str, size_gib: int) -> Path:
        folder = self.default_dir(config, uuid)
        name = self._store.get(uuid).name
        for index in range(1, 100):
            path = folder / f"{name}-{index}.{fmt}"
            if not path.exists():
                break
        else:
            raise Conflict("library.exists", f"{folder} already holds 99 extra disks")
        try:
            folder.mkdir(parents=True, exist_ok=True)
            qemu_img.create(path, fmt, size_gib, preallocate=False)
        except (qemu_img.QemuImgError, OSError) as exc:
            raise Failed("vm.disk_failed", str(exc)) from exc
        return path

    def _plug(self, live: Live, disk: Disk) -> None:
        """Into the running VM; it stays as it was when QEMU refuses."""
        uuid = live.machine.uuid
        if disk.bus == "sata":
            raise Conflict("disk.hotplug_refused", "SATA disks are only added powered off")
        machine = live.machine
        first = from_json(machine.started) if machine.started else machine
        # The controller stays when its last disk goes.
        has_scsi = "scsi" in machine.slots or any(d.bus == "scsi" for d in first.disks)
        machine.moved()
        try:
            device = {
                "driver": command.DISK_DEVICES[disk.bus],
                "id": command.device_id(disk.target),
                "drive": command.node_name(disk.target),
            }
            if disk.bus == "scsi":
                if not has_scsi:
                    port = free_port(self._runtime, uuid)
                    self._runtime.execute(
                        uuid, "device_add", driver="virtio-scsi-pci", id="scsi", bus=port
                    )
                    machine.slots["scsi"] = port
                device["bus"] = "scsi.0"
            else:
                device["bus"] = free_port(self._runtime, uuid)
            self._runtime.execute(uuid, "blockdev-add", **command.blockdev(disk))
            try:
                self._runtime.execute(uuid, "device_add", **device)
            except BackendError:
                node = {"node-name": command.node_name(disk.target)}
                self._runtime.execute(uuid, "blockdev-del", **node)
                raise
        except Failed as exc:
            raise Conflict("disk.hotplug_refused", exc.detail) from exc
        machine.slots[device["id"]] = device["bus"]
        machine.disks.append(disk)
        self._runtime.save_live(live)

    def remove(self, config: Config, uuid: str, target: str, *, delete_file: bool) -> list[str]:
        machine = self._store.get(uuid)
        path = Path(_find(machine, target).path or "")
        # The snapshots of the VM still need the file.
        if delete_file and (machine.snapshots or not self._deletable(config, uuid, path)):
            raise Conflict("disk.not_deletable", f"the file of {target} cannot be deleted")
        self._runtime.not_suspended(uuid)
        live = self._runtime.live(uuid)
        if live is not None:
            self._unplug(live, target)
        with self._store.edit(uuid) as machine:
            machine.disks = [d for d in machine.disks if d.target != target]
            machine.boot = [(k, i) for k, i in machine.boot if (k, i) != ("disk", target)]
        if not delete_file:
            return []
        try:
            resolve(path).unlink()
        except FileNotFoundError:
            return []
        except OSError as exc:
            raise Failed("disk.delete_failed", str(exc)) from exc
        return [str(path)]

    def _unplug(self, live: Live, target: str) -> None:
        running = next((d for d in live.machine.disks if d.target == target), None)
        if running is None:
            return
        if running.bus in ("sata", "ide"):
            raise Conflict("disk.unplug_refused", "SATA disks are only removed powered off")
        uuid = live.machine.uuid
        if not unplug_device(self._runtime, uuid, command.device_id(target)):
            raise Conflict("disk.unplug_refused", "the guest did not release the disk")
        self._runtime.execute(uuid, "blockdev-del", **{"node-name": command.node_name(target)})
        live.machine.moved()
        live.machine.slots.pop(command.device_id(target), None)
        live.machine.disks.remove(running)
        self._runtime.save_live(live)
