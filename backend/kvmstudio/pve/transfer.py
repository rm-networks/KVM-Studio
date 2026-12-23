"""Copies of a VM between this computer and a Proxmox VE server.

Both ways copy: the source is never changed nor removed. The VM must be
powered off, and what was made is removed when the copy fails or is cancelled.
"""

from __future__ import annotations

import contextlib
import secrets
import shutil
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

from ..backend import Backend
from ..backend.errors import BackendError
from ..backend.profiles import DiskBus, NicModel
from ..backend.types import NewVm, NicChoice
from ..config import Config
from ..errors import ApiException
from ..paths import library_root
from ..services.library import check_folder
from ..services.tasks import Task
from ..services.templates import is_template
from . import ssh
from . import vms as remote
from .client import PveClient
from .servers import Server, Servers

# Reported with the result, for the interface to say.
NO_TPM = "tpm_not_copied"
NO_FIRMWARE = "firmware_not_copied"

_PROFILE_OF = {"l24": "linux", "l26": "linux", "win11": "windows11", "win10": "windows10",
               "win8": "windows10", "win7": "windows10"}  # fmt: skip
_OSTYPE_OF = {"windows11": "win11", "windows10": "win10", "windows-server": "win11",
              "linux": "l26", "nested": "l26"}  # fmt: skip
_NIC_HERE: dict[str, NicModel] = {
    "virtio": "virtio", "e1000": "e1000e", "e1000e": "e1000e",
    "rtl8139": "rtl8139", "vmxnet3": "vmxnet3",
}  # fmt: skip
# The server hangs up after five seconds without data: a busy disk, here or
# there, is enough. Seconds waited before each new attempt.
UPLOAD_PAUSES = [5, 15, 30, 60]
# Highest number of disks Proxmox VE takes on each bus.
_SLOTS: dict[remote.Bus, int] = {"scsi": 31, "virtio": 16, "sata": 6, "ide": 4}


@dataclass(frozen=True, slots=True)
class _Volume:
    disk: remote.RemoteDisk
    format: str
    size: int


def _address(client: PveClient, node: str) -> str:
    """Where a node of the cluster answers; a server alone is the one we talk to."""
    rows = client.get("/cluster/status") or []
    members = [r for r in rows if r.get("type") == "node"]
    for row in members:
        if row.get("name") == node and len(members) > 1 and not row.get("local"):
            return str(row["ip"])
    return client.host


def _volume(client: PveClient, vm: remote.RemoteVm, volid: str) -> dict[str, Any]:
    storage = remote.check_id(volid.partition(":")[0])
    rows = client.get(f"/nodes/{vm.node}/storage/{storage}/content", vmid=vm.vmid) or []
    for row in rows:
        if row.get("volid") == volid:
            return dict(row)
    raise ApiException(409, "pve.unsupported_disk", f"{volid} cannot be read")


def prepare_download(
    servers: Servers,
    server: Server,
    backend: Backend,
    config: Config,
    vmid: int,
    *,
    name: str,
    folder: str,
    network: str | None,
    accepted_key: str | None,
) -> Callable[[Task], dict[str, Any]]:
    """Check a copy of a remote VM to this computer; the job copies it."""
    client = servers.client(server.id)
    if client.is_token or client.username != "root@pam":
        raise ApiException(403, "pve.root_only", "Reading a disk takes the root@pam account")
    vm = remote.find(client, vmid)
    if vm.state != "shutoff":
        raise ApiException(409, "vm.not_shut_off", "Power the virtual machine off first")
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
    if vm_dir.exists():
        raise ApiException(409, "library.exists", f"{vm_dir} already exists")

    if not backend.capabilities.remote_disk_copy:
        raise ApiException(409, "pve.no_copy_here", "Disks cannot be copied to this computer")
    source = remote.config_of(client, vm)
    volumes: list[_Volume] = []
    used = 0  # what the server says is written, when it knows (thin volumes)
    for disk in source.disks:
        if ":" not in disk.volume:
            raise ApiException(409, "pve.unsupported_disk", f"{disk.volume} is a disk of the host")
        row = _volume(client, vm, disk.volume)
        volumes.append(_Volume(disk, str(row.get("format", "raw")), int(row.get("size") or 1)))
        used += int(row.get("used") or 0)
    if not volumes:
        raise ApiException(409, "pve.no_disk", "The virtual machine has no disk to copy")
    free = shutil.disk_usage(parent).free
    if used > free:
        raise ApiException(409, "pve.no_space", f"{used} bytes to copy, {free} bytes free")

    address = _address(client, vm.node)
    key = server.ssh_keys.get(address)
    shown = ssh.host_key(address)
    if shown != key:
        print_ = ssh.key_fingerprint(shown)
        if accepted_key != print_:
            code = "pve.ssh_changed" if key else "pve.ssh_unknown"
            raise ApiException(409, code, print_)
        servers.accept_ssh_key(server.id, address, shown)

    def copy(
        volume: str, fmt: str, dest: Path, dest_fmt: str, tell: Callable[[float], None]
    ) -> None:
        with ssh.remote_volume(address, shown, client.secret, volume, fmt) as socket:
            backend.storage.copy_from_socket(socket, dest, dest_fmt, tell)

    def job(task: Task) -> dict[str, Any]:
        warnings = []
        vm_dir.mkdir()
        uuid = None
        try:
            total, done = sum(v.size for v in volumes), 0
            files = []
            for i, volume in enumerate(volumes):
                dest = vm_dir / (f"{name}-{i + 1}.qcow2" if i else f"{name}.qcow2")
                files.append(dest)

                def tell(part: float, done: int = done, size: int = volume.size) -> None:
                    task.report(0.97 * (done + part * size) / total, name)

                tell(0)
                copy(volume.disk.volume, volume.format, dest, "qcow2", tell)
                done += volume.size
            uuid = backend.creation.create(
                config,
                NewVm(
                    name=name,
                    folder=folder,
                    profile=_PROFILE_OF.get(source.ostype, "other"),
                    iso=None,
                    existing_disk=str(files[0]),
                    extra_disks=[str(f) for f in files[1:]],
                    existing_mode="in_place",
                    disk_gib=0,
                    disk_bus=volumes[0].disk.bus,
                    disk_format="qcow2",
                    preallocate=False,
                    memory_mib=source.memory_mib,
                    vcpus=source.sockets * source.cores,
                    nics=[
                        NicChoice(network, _NIC_HERE.get(model, "virtio"))
                        for model, _bridge in source.nics
                        if network
                    ],
                    uefi=source.uefi,
                    secure_boot=source.uefi and source.secure_boot,
                    tpm=source.tpm,
                ),
            )
            if source.notes:
                backend.hardware.set_notes(uuid, source.notes)
            if source.tpm:
                warnings.append(NO_TPM)
            if source.uefi and not _firmware_here(uuid):
                warnings.append(NO_FIRMWARE)
        except BaseException:
            if uuid is not None:
                with contextlib.suppress(Exception):
                    backend.vms.undefine(uuid, delete_nvram=True)
            shutil.rmtree(vm_dir, ignore_errors=True)
            raise
        return {"uuid": uuid, "name": name, "warnings": warnings}

    def _firmware_here(uuid: str) -> bool:
        """The UEFI boot entries: without them some systems are not found at start."""
        if source.efi_volume is None:
            return False
        dump = vm_dir / ".efivars.raw"
        try:
            row = _volume(client, vm, source.efi_volume)
            copy(source.efi_volume, str(row.get("format", "raw")), dump, "raw", lambda _p: None)
            return backend.vms.set_firmware_variables(uuid, dump)
        except (ApiException, BackendError):
            return False
        finally:
            dump.unlink(missing_ok=True)

    return job


def import_storage(client: PveClient, node: str) -> str:
    """The storage of the node that takes uploaded disks, the one with the most room."""
    found = [s for s in remote.storages(client, node) if "import" in s.content]
    if not found:
        raise ApiException(
            409, "pve.no_import_storage", f"No storage of {node} takes the content type Import"
        )
    return max(found, key=lambda s: s.free).name


def prepare_upload(
    client: PveClient,
    backend: Backend,
    config: Config,
    uuid: str,
    *,
    node: str,
    storage: str,
    bridge: str | None,
    name: str,
) -> Callable[[Task], dict[str, Any]]:
    """Check a copy of a VM of this computer to the server; the job copies it."""
    record = backend.vms.record(uuid)
    if record.active or record.summary.state != "shutoff":
        raise ApiException(409, "vm.not_shut_off", "Power the virtual machine off first")
    remote.check_id(node)
    remote.check_id(storage)
    remote.check_name(name)
    hardware, options = backend.hardware.get(uuid), backend.options.get(uuid)
    paths = {d.target: d for d in record.disks if d.device == "disk" and d.path}
    disks: list[tuple[str, Path, str]] = []
    slots: dict[remote.Bus, int] = {}
    for drive in hardware.disks:
        disk = paths.get(drive.target)
        if disk is None or disk.path is None:
            continue
        if disk.source_type != "file":
            raise ApiException(422, "clone.unsupported_disk", f"{disk.target} is not a file")
        if backend.storage.image_info(Path(disk.path), disk.format) is None:
            raise ApiException(403, "clone.unreadable_disk", f"Cannot read {disk.path}")
        bus = _bus_there(drive.bus)
        slot = slots.get(bus, 0)
        if slot >= _SLOTS[bus]:
            raise ApiException(409, "pve.too_many_disks", f"too many {bus} disks")
        slots[bus] = slot + 1
        disks.append((f"{bus}{slot}", Path(disk.path), disk.format))
    if not disks:
        raise ApiException(409, "pve.no_disk", "The virtual machine has no disk to copy")
    staging = import_storage(client, node)
    root = library_root(config)
    space = root if root is not None and root.is_dir() else disks[0][1].parent
    uefi = options.firmware == "uefi"

    form = remote.definition(
        remote.NewRemoteVm(
            node=node,
            name=name,
            ostype=_OSTYPE_OF.get(options.profile or "", "other"),
            memory_mib=hardware.memory_mib,
            cores=hardware.vcpus,
            storage=storage,
            disk_gib=0,
            bus="scsi",
            bridge=None,
            nic_model="virtio",
            iso=None,
            uefi=uefi,
            secure_boot=options.secure_boot,
            tpm=options.tpm,
            start=False,
        )
    )
    if options.notes:
        form["description"] = options.notes
    if bridge:
        remote.check_id(bridge)
        for i, nic in enumerate(hardware.nics):
            model = nic.model if nic.model in _NIC_HERE else "virtio"
            form[f"net{i}"] = f"{model},bridge={bridge}"
    form["boot"] = f"order={disks[0][0]}"

    def job(task: Task) -> dict[str, Any]:
        warnings = [NO_TPM] if options.tpm else []
        sent: list[str] = []
        base = f"/nodes/{node}/storage/{staging}"
        work = Path(tempfile.mkdtemp(prefix=".transfer-", dir=space))
        try:
            stem = f"kvmstudio-{secrets.token_hex(6)}"

            def send(file: Path, on_part: Callable[[float], None]) -> str:
                size, done = file.stat().st_size or 1, 0

                def on_sent(count: int) -> None:
                    nonlocal done
                    done += count
                    on_part(min(1.0, done / size))

                volume = f"{staging}:import/{file.name}"
                sent.append(volume)
                for pause in [*UPLOAD_PAUSES, None]:
                    done = 0
                    try:
                        upid = client.upload(f"{base}/upload", {"content": "import"}, file, on_sent)
                        break
                    except ApiException as exc:
                        if exc.code != "pve.unreachable":
                            raise
                        if pause is None:
                            raise ApiException(503, "pve.upload_cut", exc.detail) from exc
                    for _ in range(pause):
                        task.report(task.progress)  # raises once cancelled
                        time.sleep(1)
                client.wait(upid, lambda: task.report(task.progress))
                return volume

            share = 0.9 / len(disks)
            for i, (slot, path, fmt) in enumerate(disks):
                image = work / f"{stem}-{i}.qcow2"

                def converted(part: float, i: int = i) -> None:
                    task.report(share * (i + 0.4 * part), name)

                def uploaded(part: float, i: int = i) -> None:
                    task.report(share * (i + 0.4 + 0.6 * part), name)

                backend.storage.copy_with_progress(path, fmt, image, "qcow2", converted)
                form[slot] = f"{storage}:0,import-from={send(image, uploaded)}"
                image.unlink()
            if uefi:
                variables = work / f"{stem}-efi.raw"
                given = backend.vms.firmware_variables(uuid, variables)
                if given:
                    volume = send(variables, lambda _p: None)
                    form["efidisk0"] += f",import-from={volume}"
                    form["efidisk0"] = form["efidisk0"].replace(f"{storage}:1", f"{storage}:0")
                elif given is False:
                    warnings.append(NO_FIRMWARE)
            task.report(0.92, name)
            vmid = remote.next_id(client)
            form["vmid"] = vmid
            # Not cancelled halfway: the server removes what it made if it fails.
            client.wait(client.post(f"/nodes/{node}/qemu", form))
            if is_template(record.metadata):
                client.wait(client.post(f"/nodes/{node}/qemu/{vmid}/template"))
        finally:
            shutil.rmtree(work, ignore_errors=True)
            for volume in sent:
                with contextlib.suppress(ApiException):
                    client.wait(client.delete(f"{base}/content/{quote(volume, safe='')}"))
        return {"vmid": vmid, "name": name, "warnings": warnings}

    return job


def _bus_there(bus: str) -> remote.Bus:
    known: dict[DiskBus | str, remote.Bus] = {
        "virtio": "virtio", "scsi": "scsi", "sata": "sata", "ide": "ide",
    }  # fmt: skip
    return known.get(bus, "sata")  # Proxmox VE has no NVMe disks
