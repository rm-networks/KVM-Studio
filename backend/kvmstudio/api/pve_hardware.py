"""Devices, options and snapshots of the VMs of a server (owner only)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from ..context import Context
from ..pve import guest_tools, hardware, snapshots
from ..pve import node as nodes
from ..pve import vms as remote
from ..pve.client import PveClient
from ..pve.guest_files import RemoteFiles
from ..services import guest_files
from ..services.tasks import Task, TaskRegistry
from ..services.unfinished import Leftovers
from . import copies
from .clone import TaskInfo, task_info
from .guest import (
    AgentStatus,
    EjectResult,
    FetchFile,
    GuestToolsInfo,
    InsertRequest,
    InsertResult,
    SendFile,
    installer_of,
)
from .pve_node import TerminalKey

router = APIRouter(prefix="/pve/servers/{server_id}/vms/{vmid}", tags=["pve"])


class PveDrive(BaseModel):
    key: str
    kind: hardware.DriveKind
    bus: str
    volume: str
    size: str


class PveNic(BaseModel):
    key: str
    model: str
    mac: str
    bridge: str
    vlan: int | None
    firewall: bool
    connected: bool


class PveHardware(BaseModel):
    digest: str
    memory_mib: int
    sockets: int
    cores: int
    cpu: str
    display: str
    ostype: str
    uefi: bool
    tpm: bool
    clipboard: bool
    agent: bool
    autostart: bool
    protection: bool
    notes: str
    tags: list[str]
    boot: list[str]
    drives: list[PveDrive]
    nics: list[PveNic]
    pending: list[str]


class PveOptionsChange(BaseModel):
    digest: str
    name: str | None = None
    memory_mib: int | None = Field(default=None, ge=16)
    sockets: int | None = Field(default=None, ge=1, le=16)
    cores: int | None = Field(default=None, ge=1, le=512)
    cpu: str | None = None
    display: str | None = None
    agent: bool | None = None
    autostart: bool | None = None
    protection: bool | None = None
    notes: str | None = Field(default=None, max_length=8192)
    tags: list[str] | None = None
    boot: list[str] | None = None


class PveDiskCreate(BaseModel):
    digest: str
    bus: remote.Bus = "scsi"
    storage: str
    size_gib: int = Field(ge=1, le=65536)
    format: hardware.DiskFormat | None = None
    discard: bool = False
    ssd: bool = False


class PveDiskResize(BaseModel):
    digest: str
    size_gib: int = Field(ge=1, le=131072)


class PveDiskMove(BaseModel):
    digest: str
    storage: str
    # None: as the server chooses for this storage.
    format: Literal["raw", "qcow2"] | None = None


class PveDiskAttach(BaseModel):
    digest: str
    bus: remote.Bus = "scsi"


class PveMedia(BaseModel):
    digest: str
    # None: the drive is empty.
    volume: str | None = None


class PveNicChange(BaseModel):
    digest: str
    model: hardware.NicModel = "virtio"
    bridge: str = ""
    vlan: int | None = Field(default=None, ge=1, le=4094)
    firewall: bool = False
    connected: bool = True


class PveDevice(BaseModel):
    key: str


class PveSnapshot(BaseModel):
    name: str
    description: str
    created: int
    memory: bool
    parent: str | None
    current: bool
    # Copied from elsewhere without the memory it had: the VM starts when it is gone back to.
    memory_left: bool = False


class PveSnapshotCreate(BaseModel):
    name: str
    description: str = Field(default="", max_length=8192)
    memory: bool = False


def _vm(request: Request, server_id: str, vmid: int) -> tuple[PveClient, remote.RemoteVm]:
    client: PveClient = request.app.state.pve_servers.client(server_id)
    return client, remote.find(client, vmid)


def _guest(request: Request, server_id: str, vmid: int) -> tuple[PveClient, remote.RemoteVm]:
    """A VM or a container."""
    client: PveClient = request.app.state.pve_servers.client(server_id)
    return client, remote.find(client, vmid, containers=True)


@router.get("/hardware")
def get_hardware(request: Request, server_id: str, vmid: int) -> PveHardware:
    return PveHardware.model_validate(
        hardware.get(*_vm(request, server_id, vmid)), from_attributes=True
    )


@router.put("", status_code=204)
def change_vm(request: Request, server_id: str, vmid: int, body: PveOptionsChange) -> Response:
    wanted = hardware.OptionsChange(**body.model_dump(exclude={"digest"}))
    hardware.change(*_vm(request, server_id, vmid), body.digest, wanted)
    return Response(status_code=204)


@router.post("/disks", status_code=201)
def add_disk(request: Request, server_id: str, vmid: int, body: PveDiskCreate) -> PveDevice:
    key = hardware.add_disk(
        *_vm(request, server_id, vmid),
        body.digest,
        bus=body.bus,
        storage=body.storage,
        size_gib=body.size_gib,
        options=hardware.DriveOptions(body.format, body.discard, body.ssd),
    )
    return PveDevice(key=key)


@router.post("/disks/{key}/attach", status_code=201)
def attach_disk(
    request: Request, server_id: str, vmid: int, key: str, body: PveDiskAttach
) -> PveDevice:
    vm = _vm(request, server_id, vmid)
    return PveDevice(key=hardware.attach(*vm, body.digest, key, body.bus))


@router.put("/disks/{key}/size", status_code=204)
def resize_disk(
    request: Request, server_id: str, vmid: int, key: str, body: PveDiskResize
) -> Response:
    hardware.resize(*_vm(request, server_id, vmid), body.digest, key, body.size_gib)
    return Response(status_code=204)


@router.post("/disks/{key}/move", status_code=202)
def move_disk(request: Request, server_id: str, vmid: int, key: str, body: PveDiskMove) -> TaskInfo:
    """To another storage: follow /tasks/{id}."""
    client, vm = _vm(request, server_id, vmid)
    upid = hardware.move_disk(client, vm, body.digest, key, body.storage, body.format)

    def job(task: Task) -> dict[str, object]:
        nodes.follow(client, upid, task, vm.name)
        return {"name": vm.name}

    registry: TaskRegistry = request.app.state.tasks
    return task_info(registry.start("pve_move_disk", job, vm.name))


@router.delete("/drives/{key}", status_code=204)
def remove_drive(
    request: Request, server_id: str, vmid: int, key: str, digest: str, erase: bool = False
) -> Response:
    hardware.remove_drive(*_vm(request, server_id, vmid), digest, key, erase=erase)
    return Response(status_code=204)


@router.post("/cdroms", status_code=201)
def add_cdrom(request: Request, server_id: str, vmid: int, body: PveMedia) -> PveDevice:
    vm = _vm(request, server_id, vmid)
    return PveDevice(key=hardware.add_cdrom(*vm, body.digest, body.volume))


@router.put("/cdroms/{key}", status_code=204)
def set_media(request: Request, server_id: str, vmid: int, key: str, body: PveMedia) -> Response:
    hardware.set_media(*_vm(request, server_id, vmid), body.digest, key, body.volume)
    return Response(status_code=204)


def _nic(body: PveNicChange) -> hardware.NicOptions:
    return hardware.NicOptions(**body.model_dump(exclude={"digest"}))


@router.post("/nics", status_code=201)
def add_nic(request: Request, server_id: str, vmid: int, body: PveNicChange) -> PveDevice:
    vm = _vm(request, server_id, vmid)
    return PveDevice(key=hardware.add_nic(*vm, body.digest, _nic(body)))


@router.put("/nics/{key}", status_code=204)
def update_nic(
    request: Request, server_id: str, vmid: int, key: str, body: PveNicChange
) -> Response:
    hardware.update_nic(*_vm(request, server_id, vmid), body.digest, key, _nic(body))
    return Response(status_code=204)


@router.delete("/nics/{key}", status_code=204)
def remove_nic(request: Request, server_id: str, vmid: int, key: str, digest: str) -> Response:
    hardware.remove_nic(*_vm(request, server_id, vmid), digest, key)
    return Response(status_code=204)


@router.post("/files/send", status_code=202)
def send_file(request: Request, server_id: str, vmid: int, body: SendFile) -> TaskInfo:
    """Copy files and folders of this computer into the guest: follow /tasks/{id}."""
    client, vm = _vm(request, server_id, vmid)
    files, target = RemoteFiles(client, vm), vm.name
    paths = [Path(p).expanduser() for p in body.paths]

    def build(cut: Leftovers | None) -> copies.Job:
        # What was cut may have put some of its files in place.
        replace = body.replace or cut is not None
        return guest_files.prepare_send(
            files, paths, body.folder, replace=replace, vm=f"{server_id}/{vmid}"
        )

    return copies.start(request, "guest_files", body, target, build)


@router.post("/files/fetch", status_code=202)
def fetch_file(request: Request, server_id: str, vmid: int, body: FetchFile) -> TaskInfo:
    """Copy files of the guest to this computer: follow /tasks/{id}."""
    client, vm = _vm(request, server_id, vmid)
    files, target = RemoteFiles(client, vm), vm.name
    folder = Path(body.folder).expanduser()

    def build(_cut: Leftovers | None) -> copies.Job:
        return guest_files.prepare_fetch(files, body.paths, folder, vm=f"{server_id}/{vmid}")

    return copies.start(request, "guest_files", body, target, build)


@router.get("/guest-tools")
def tools(ctx: Context, request: Request, server_id: str, vmid: int) -> GuestToolsInfo:
    found = guest_tools.state(*_vm(request, server_id, vmid), ctx.config)
    return GuestToolsInfo.model_validate(found, from_attributes=True)


@router.post("/guest-tools")
def insert_tools(
    ctx: Context, request: Request, server_id: str, vmid: int, body: InsertRequest
) -> InsertResult:
    """Send the tools CD to the server unless it has it, and put it in a drive."""
    vm = _vm(request, server_id, vmid)
    drive, restart = guest_tools.insert(*vm, ctx.config, body.family)
    return InsertResult(drive=drive, restart_required=restart, installer=installer_of(body.family))


@router.post("/guest-tools/eject")
def eject_tools(request: Request, server_id: str, vmid: int) -> EjectResult:
    return EjectResult(drives=guest_tools.eject(*_vm(request, server_id, vmid)))


@router.get("/agent")
def agent(request: Request, server_id: str, vmid: int) -> AgentStatus:
    client, vm = _vm(request, server_id, vmid)
    return AgentStatus(responding=vm.state == "running" and guest_tools.agent_responds(client, vm))


@router.post("/terminal")
def terminal(request: Request, server_id: str, vmid: int) -> TerminalKey:
    """The serial console of the VM; the key goes to the console WebSocket at once."""
    client, vm = _guest(request, server_id, vmid)
    tickets: remote.ConsoleTickets = request.app.state.pve_tickets
    return TerminalKey(key=tickets.open_terminal(client, server_id, remote.path_of(vm)))


@router.get("/snapshots")
def list_snapshots(request: Request, server_id: str, vmid: int) -> list[PveSnapshot]:
    found = snapshots.all_of(*_guest(request, server_id, vmid))
    return [PveSnapshot.model_validate(s, from_attributes=True) for s in found]


def _follow(request: Request, client: PveClient, upid: object, name: str) -> TaskInfo:
    def job(task: Task) -> dict[str, object]:
        client.wait(upid)  # not cancelled halfway: the server goes on by itself
        task.report(1, name)
        return {"name": name}

    registry: TaskRegistry = request.app.state.tasks
    return task_info(registry.start("pve_snapshot", job))


@router.post("/snapshots", status_code=202)
def take_snapshot(request: Request, server_id: str, vmid: int, body: PveSnapshotCreate) -> TaskInfo:
    client, vm = _guest(request, server_id, vmid)
    upid = snapshots.take(client, vm, body.name, body.description, memory=body.memory)
    return _follow(request, client, upid, body.name)


@router.post("/snapshots/{name}/revert", status_code=202)
def revert_snapshot(request: Request, server_id: str, vmid: int, name: str) -> TaskInfo:
    client, vm = _guest(request, server_id, vmid)
    return _follow(request, client, snapshots.revert(client, vm, name), name)


@router.delete("/snapshots/{name}", status_code=202)
def delete_snapshot(request: Request, server_id: str, vmid: int, name: str) -> TaskInfo:
    client, vm = _guest(request, server_id, vmid)
    return _follow(request, client, snapshots.delete(client, vm, name), name)
