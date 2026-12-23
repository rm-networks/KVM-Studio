"""Copies of a VM from and to a Proxmox VE server (see services.copies)."""

from __future__ import annotations

import contextlib
import secrets
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

from ..backend import Backend
from ..backend.errors import BackendError
from ..backend.profiles import DiskBus
from ..config import Config
from ..errors import ApiException
from ..services import unfinished
from ..services.copies import (
    NO_FIRMWARE,
    NO_TPM,
    Source,
    SourceDisk,
    Tell,
    Written,
    powered_off,
    with_disks,
    working_space,
)
from ..services.tasks import Task
from ..services.unfinished import Sent
from . import ssh
from . import vms as remote
from .client import PveClient
from .servers import Server, Servers
from .upload import send_file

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


# volume, its format, the file to write and its format, how far it is.
_Read = Callable[[str, str, Path, str, Tell], None]


def _reader(
    servers: Servers,
    server: Server,
    backend: Backend,
    client: PveClient,
    node: str,
    accepted_key: str | None,
) -> _Read:
    """Reads volumes over SSH, once the key of the server is accepted."""
    if not backend.capabilities.remote_disk_copy:
        raise ApiException(409, "pve.no_copy_here", "Disks cannot be copied to this computer")
    address = _address(client, node)
    key = server.ssh_keys.get(address)
    shown = ssh.host_key(address)
    if shown != key:
        print_ = ssh.key_fingerprint(shown)
        if accepted_key != print_:
            code = "pve.ssh_changed" if key else "pve.ssh_unknown"
            raise ApiException(409, code, print_)
        servers.accept_ssh_key(server.id, address, shown)

    def copy(volume: str, fmt: str, dest: Path, dest_fmt: str, tell: Tell) -> None:
        with ssh.remote_volume(address, shown, client.secret, volume, fmt) as socket:
            backend.storage.copy_from_socket(socket, dest, dest_fmt, tell)

    return copy


def source(
    servers: Servers, server: Server, backend: Backend, vmid: int, accepted_key: str | None
) -> Source:
    """A VM of the server, whose disks are read over SSH."""
    client = servers.client(server.id)
    if client.is_token or client.username != "root@pam":
        raise ApiException(403, "pve.root_only", "Reading a disk takes the root@pam account")
    vm = remote.find(client, vmid)
    powered_off(vm.state)
    config = remote.config_of(client, vm)
    reader: list[_Read] = []

    def unlock() -> None:
        reader.append(_reader(servers, server, backend, client, vm.node, accepted_key))

    def fetch(volume: _Volume) -> Callable[[Task, Path, Written, Tell], None]:
        def write(task: Task, dest: Path, written: Written, tell: Tell) -> None:
            def step(part: float) -> None:
                task.measure("receiving", int(part * volume.size), volume.size)
                tell(part)

            step(0)
            reader[0](volume.disk.volume, volume.format, dest, written, step)

        return write

    def firmware(file: Path) -> bool:
        if config.efi_volume is None:
            return False
        try:
            row = _volume(client, vm, config.efi_volume)
            fmt = str(row.get("format", "raw"))
            reader[0](config.efi_volume, fmt, file, "raw", lambda _p: None)
        except (ApiException, BackendError):
            return False
        return True

    volumes, used = [], 0
    for disk in config.disks:
        if ":" not in disk.volume:
            raise ApiException(409, "pve.unsupported_disk", f"{disk.volume} is a disk of the host")
        row = _volume(client, vm, disk.volume)
        volumes.append(_Volume(disk, str(row.get("format", "raw")), int(row.get("size") or 1)))
        used += int(row.get("used") or 0)  # only told for thin volumes
    return Source(
        host=server.host,
        name=vm.name,
        ostype=config.ostype,
        memory_mib=config.memory_mib,
        sockets=config.sockets,
        cores=config.cores,
        uefi=config.uefi,
        secure_boot=config.secure_boot,
        tpm=config.tpm,
        notes=config.notes,
        nics=[model for model, _bridge in config.nics],
        disks=with_disks([SourceDisk(v.disk.bus, v.size, fetch(v), v.disk.key) for v in volumes]),
        template=vm.template,
        used=used,
        firmware=firmware,
        unlock=unlock,
    )


def import_storage(client: PveClient, node: str) -> remote.Storage:
    """The storage of the node that takes uploaded disks, the one with the most room."""
    found = [s for s in remote.storages(client, node) if "import" in s.content]
    if not found:
        raise ApiException(
            409, "pve.no_import_storage", f"No storage of {node} takes the content type Import"
        )
    return max(found, key=lambda s: s.free)


def _places(disks: list[SourceDisk]) -> list[str]:
    """Where each disk goes in the new VM: where it was, or the next place of its bus."""
    places: list[str] = []
    slots: dict[remote.Bus, int] = {}
    for disk in disks:
        if disk.key is not None:
            places.append(disk.key)
            continue
        bus = _bus_there(disk.bus)
        slot = slots.get(bus, 0)
        if slot >= _SLOTS[bus]:
            raise ApiException(409, "pve.too_many_disks", f"too many {bus} disks")
        slots[bus] = slot + 1
        places.append(f"{bus}{slot}")
    return places


def to_server(
    source: Source,
    client: PveClient,
    config: Config,
    *,
    node: str,
    storage: str,
    bridge: str | None,
    name: str,
) -> Callable[[Task], dict[str, Any]]:
    """Check a copy to the server; the job makes it. Its disks go through this computer."""
    for value in (node, storage, *([bridge] if bridge else [])):
        remote.check_id(value)
    remote.check_name(name)
    places = _places(source.disks)
    space = working_space(config, source)
    staging = import_storage(client, node).name
    source.unlock()

    form = remote.definition(
        remote.NewRemoteVm(
            node=node,
            name=name,
            ostype=source.ostype,
            memory_mib=source.memory_mib,
            cores=source.cores,
            sockets=source.sockets,
            storage=storage,
            disk_gib=0,
            bus="scsi",
            bridge=None,
            nic_model="virtio",
            iso=None,
            uefi=source.uefi,
            secure_boot=source.secure_boot,
            tpm=source.tpm,
            start=False,
        )
    )
    if source.notes:
        form["description"] = source.notes
    if bridge:
        for i, model in enumerate(source.nics):
            form[f"net{i}"] = f"{model},bridge={bridge}"
    form["boot"] = f"order={places[0]}"

    def job(task: Task) -> dict[str, Any]:
        told = [NO_TPM] if source.tpm else []
        sent: list[str] = []
        base = f"/nodes/{node}/storage/{staging}"
        work = Path(tempfile.mkdtemp(prefix=".transfer-", dir=space))
        task.leftovers.add_folder(work)
        task.source, task.destination = source.host, client.host
        try:
            stem = f"kvmstudio-{secrets.token_hex(6)}"

            def send(file: Path, on_part: Callable[[float], None]) -> str:
                volume = f"{staging}:import/{file.name}"
                sent.append(volume)
                task.leftovers.add_sent(Sent(client.host, client.port, node, volume))
                return send_file(client, task, node, staging, "import", file, on_part)

            share = 0.9 / len(source.disks)
            for i, (place, disk) in enumerate(zip(places, source.disks, strict=True)):
                image = work / f"{stem}-{i}.qcow2"

                def converted(part: float, i: int = i) -> None:
                    task.report(share * (i + 0.4 * part), name)

                def uploaded(part: float, i: int = i) -> None:
                    task.report(share * (i + 0.4 + 0.6 * part), name)

                converted(0)
                disk.write(task, image, "qcow2", converted)
                # It goes through this storage, often the system disk of the server.
                size, free = image.stat().st_size, import_storage(client, node).free
                if size > free:
                    detail = f"{size} bytes to copy, {free} bytes free on {staging}"
                    raise ApiException(409, "pve.no_space_there", detail)
                form[place] = f"{storage}:0,import-from={send(image, uploaded)}"
                image.unlink()
            if source.uefi:
                variables = work / f"{stem}-efi.raw"
                given = source.firmware(variables) if source.firmware else False
                if given:
                    volume = send(variables, lambda _p: None)
                    form["efidisk0"] += f",import-from={volume}"
                    form["efidisk0"] = form["efidisk0"].replace(f"{storage}:1", f"{storage}:0")
                elif given is False:
                    told.append(NO_FIRMWARE)
            task.report(0.92, name)
            task.enter("creating")
            # Not cancelled halfway: the server removes what it made if it fails.
            vmid = _create_there(client, node, form)
            if source.template:
                client.wait(client.post(f"/nodes/{node}/qemu/{vmid}/template"))
        finally:
            shutil.rmtree(work, ignore_errors=True)
            for volume in sent:
                with contextlib.suppress(ApiException):
                    client.wait(client.delete(f"{base}/content/{quote(volume, safe='')}"))
                    task.leftovers.removed(volume)
        return {"vmid": vmid, "name": name, "warnings": told}

    return job


def _create_there(client: PveClient, node: str, form: dict[str, Any]) -> int:
    """Under the next free number, or the one after when someone takes it first."""
    for last in (False, False, True):
        vmid = remote.next_id(client)
        try:
            client.wait(client.post(f"/nodes/{node}/qemu", {**form, "vmid": vmid}))
            return vmid
        except ApiException as exc:
            if last or "already exists" not in exc.detail:
                raise
    raise AssertionError  # the last attempt returns or raises


def clean(client: PveClient) -> list[str]:
    """Remove what copies that were cut left on the server."""

    def delete(node: str, volume: str) -> None:
        storage = volume.partition(":")[0]
        path = f"/nodes/{node}/storage/{storage}/content/{quote(volume, safe='')}"
        try:
            client.wait(client.delete(path))
        except ApiException as exc:
            if exc.code == "pve.unreachable":
                raise OSError(exc.detail) from exc  # kept for the next connection

    return unfinished.clean_there(client.host, client.port, delete)


def _bus_there(bus: str) -> remote.Bus:
    known: dict[DiskBus | str, remote.Bus] = {
        "virtio": "virtio", "scsi": "scsi", "sata": "sata", "ide": "ide",
    }  # fmt: skip
    return known.get(bus, "sata")  # Proxmox VE has no NVMe disks
