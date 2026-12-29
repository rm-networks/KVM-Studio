"""ESXi servers and their VMs (owner only).

The same shapes as the Proxmox VE servers wherever both can do it, so the
interface shows them the same way; what ESXi does not do has no route here.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field, SecretStr

from ..context import Context
from ..errors import ApiException
from ..esxi import access, devices, guest_text, guest_tools, host, transfer, vcenter, vms
from ..esxi.client import DEFAULT_PORT, EsxiClient
from ..esxi.guest import ToolsGuest
from ..esxi.servers import EsxiServers
from ..pve.access import Permission
from ..pve.console import TERMINAL
from ..pve.hardware import NicOptions, OptionsChange
from ..pve.vms import ConsoleTicket, ConsoleTickets, NewRemoteVm, RemoteVm
from ..services import activity, guest_files
from ..services.copies import from_computer, to_computer
from ..services.tasks import Task, TaskRegistry
from ..services.unfinished import Leftovers
from . import copies
from .clone import TaskInfo, task_info
from .guest import AgentStatus, EjectResult, FetchFile, GuestToolsInfo, InsertResult, SendFile
from .pve import (
    ConnectRequest,
    ConsoleKey,
    CreateRequest,
    DownloadRequest,
    MigrateRequest,
    PowerRequest,
    PveMigration,
    PveNode,
    PveServer,
    PveVm,
    ServerName,
    TransferRequest,
    UploadRequest,
    forgotten,
    shown_server,
    signed_in,
)
from .pve_access import PveAccess, PveNewUser, PvePermissionChange
from .pve_hardware import (
    PveDevice,
    PveDiskCreate,
    PveDiskResize,
    PveHardware,
    PveMedia,
    PveNicChange,
    PveOptionsChange,
    PveSnapshot,
    PveSnapshotCreate,
)
from .pve_node import (
    ImageUpload,
    NodePowerRequest,
    PveImage,
    PveLogRow,
    PveTask,
    PveUsage,
    PveVolume,
    TerminalKey,
)

router = APIRouter(prefix="/esxi/servers", tags=["esxi"])
VM = "/{server_id}/vms/{vmid}"
NODE = "/{server_id}/nodes/{node}"


class EsxiConnect(ConnectRequest):
    port: int = Field(default=DEFAULT_PORT, ge=1, le=65535)


class EsxiNetwork(BaseModel):
    name: str
    switch: str
    vlan: int
    uplinks: list[str]
    management: bool


class EsxiVlan(BaseModel):
    # 4095: every VLAN goes through, tagged.
    vlan: int = Field(default=0, ge=0, le=4095)


class EsxiNetworkCreate(EsxiVlan):
    name: str = Field(max_length=47)
    # None: a new switch with no way out.
    switch: str | None = None


def _servers(request: Request) -> EsxiServers:
    servers: EsxiServers = request.app.state.esxi_servers
    return servers


def _client(request: Request, server_id: str) -> EsxiClient:
    return _servers(request).client(server_id)


def _vm(request: Request, server_id: str, vmid: int) -> tuple[EsxiClient, RemoteVm]:
    client = _client(request, server_id)
    vm = vms.find(client, vmid)
    return client.on(vm.node), vm


def _task(request: Request, kind: str, job: Callable[[Task], dict[str, object]]) -> TaskInfo:
    registry: TaskRegistry = request.app.state.tasks
    return task_info(registry.start(kind, job))


NO_CONTENT = 204


@router.get("")
def list_servers(request: Request) -> list[PveServer]:
    servers = _servers(request)
    return [shown_server(servers, s) for s in servers.all()]


@router.post("", status_code=201)
def connect(request: Request, body: EsxiConnect) -> PveServer:
    servers = _servers(request)
    activity.about(body.host)
    server = signed_in(servers, body)
    client = servers.client(server.id)
    copies.clean_later(request, server.host, lambda: transfer.clean(client))
    return shown_server(servers, server)


@router.post("/{server_id}/disconnect", status_code=NO_CONTENT)
def disconnect(request: Request, server_id: str) -> Response:
    _servers(request).disconnect(server_id)
    return Response(status_code=NO_CONTENT)


@router.patch("/{server_id}", status_code=NO_CONTENT)
def rename(request: Request, server_id: str, body: ServerName) -> Response:
    _servers(request).rename(server_id, body.name)
    return Response(status_code=NO_CONTENT)


@router.delete("/{server_id}", status_code=NO_CONTENT)
def forget(request: Request, server_id: str) -> Response:
    forgotten(_servers(request), server_id)
    return Response(status_code=NO_CONTENT)


# The hosts: an ESXi server is alone, and its only node is its own address.


@router.get("/{server_id}/nodes")
def list_nodes(request: Request, server_id: str) -> list[str]:
    client = _client(request, server_id)
    found = [place.node for place in client.places()]
    if client.vcenter:
        _servers(request).keep_members(server_id, {name: [name] for name in found})
    return found


@router.get(NODE)
def node_resources(request: Request, server_id: str, node: str) -> PveNode:
    found = host.resources(_client(request, server_id).on(node))
    return PveNode.model_validate(found, from_attributes=True)


@router.get(NODE + "/usage")
def usage(request: Request, server_id: str, node: str) -> PveUsage:
    return PveUsage.model_validate(
        host.usage(_client(request, server_id).on(node)), from_attributes=True
    )


@router.get(NODE + "/tasks")
def tasks(request: Request, server_id: str, node: str) -> list[PveTask]:
    rows = host.tasks(_client(request, server_id).on(node))
    return [PveTask.model_validate(r, from_attributes=True) for r in rows]


@router.get(NODE + "/log")
def log(request: Request, server_id: str, node: str) -> list[PveLogRow]:
    rows = host.log(_client(request, server_id).on(node))
    return [PveLogRow.model_validate(r, from_attributes=True) for r in rows]


@router.post(NODE + "/power", status_code=NO_CONTENT)
def node_power(request: Request, server_id: str, node: str, body: NodePowerRequest) -> Response:
    host.power(_client(request, server_id).on(node), body.action)
    return Response(status_code=NO_CONTENT)


@router.get(NODE + "/storages/{storage}")
def volumes(request: Request, server_id: str, node: str, storage: str) -> list[PveVolume]:
    found = host.volumes(_client(request, server_id).on(node), storage)
    return [PveVolume.model_validate(v, from_attributes=True) for v in found]


@router.post(NODE + "/shell")
def shell(ctx: Context, request: Request, server_id: str, node: str) -> TerminalKey:
    """A terminal on the server, over SSH; the key goes to the console WebSocket at once."""
    if not ctx.backend.capabilities.ssh_terminal:
        raise ApiException(409, "copy.not_here", "Not on this system")
    if _client(request, server_id).vcenter:
        raise ApiException(409, "esxi.not_on_vcenter", node)
    tickets: ConsoleTickets = request.app.state.pve_tickets
    return TerminalKey(key=tickets.keep(server_id, ConsoleTicket(TERMINAL, "")))


ACCESS = "/{server_id}/access"


@router.get(ACCESS)
def read_access(request: Request, server_id: str) -> PveAccess:
    return PveAccess.model_validate(access.read(_client(request, server_id)), from_attributes=True)


@router.post(ACCESS + "/users", status_code=NO_CONTENT)
def create_user(request: Request, server_id: str, body: PveNewUser) -> Response:
    activity.about(body.name)
    access.create_user(_client(request, server_id), body.name, body.password, body.comment)
    return Response(status_code=NO_CONTENT)


@router.delete(ACCESS + "/users/{user}", status_code=NO_CONTENT)
def delete_user(request: Request, server_id: str, user: str) -> Response:
    activity.about(user)
    access.delete_user(_client(request, server_id), user)
    return Response(status_code=NO_CONTENT)


@router.put(ACCESS + "/permissions", status_code=NO_CONTENT)
def set_permission(request: Request, server_id: str, body: PvePermissionChange) -> Response:
    activity.about(f"{body.who} {body.path} {body.role}")
    wanted = Permission(body.path, body.kind, body.who, body.role, body.propagate)
    access.set_permission(_client(request, server_id), wanted, body.given)
    return Response(status_code=NO_CONTENT)


@router.get(NODE + "/images")
def images(request: Request, server_id: str, node: str) -> list[PveImage]:
    found = host.files_there(_client(request, server_id).on(node))
    return [PveImage.model_validate(i, from_attributes=True) for i in found]


@router.post(NODE + "/images", status_code=202)
def send_image(request: Request, server_id: str, node: str, body: ImageUpload) -> TaskInfo:
    """Send a file of this computer to the server: follow /tasks/{id}."""
    file = Path(body.path).expanduser()
    job = host.prepare_file(_client(request, server_id).on(node), body.storage, file)
    return _task(request, "pve_image", job)


@router.delete(NODE + "/images", status_code=NO_CONTENT)
def delete_image(request: Request, server_id: str, node: str, volume: str) -> Response:
    host.delete_file(_client(request, server_id).on(node), volume)
    return Response(status_code=NO_CONTENT)


@router.get("/{server_id}/networks")
def networks(request: Request, server_id: str, node: str = "") -> list[EsxiNetwork]:
    found = host.networks(_client(request, server_id).on(node))
    return [EsxiNetwork.model_validate(n, from_attributes=True) for n in found]


@router.post("/{server_id}/networks", status_code=NO_CONTENT)
def create_network(
    request: Request, server_id: str, body: EsxiNetworkCreate, node: str = ""
) -> Response:
    host.create_network(_client(request, server_id).on(node), body.name, body.switch, body.vlan)
    return Response(status_code=NO_CONTENT)


@router.put("/{server_id}/networks/{name}", status_code=NO_CONTENT)
def change_network(
    request: Request, server_id: str, name: str, body: EsxiVlan, node: str = ""
) -> Response:
    host.set_vlan(_client(request, server_id).on(node), name, body.vlan)
    return Response(status_code=NO_CONTENT)


@router.delete("/{server_id}/networks/{name}", status_code=NO_CONTENT)
def delete_network(request: Request, server_id: str, name: str, node: str = "") -> Response:
    host.delete_network(_client(request, server_id).on(node), name)
    return Response(status_code=NO_CONTENT)


# VMs


@router.get("/{server_id}/vms")
def list_vms(request: Request, server_id: str) -> list[PveVm]:
    found = vms.list_vms(_client(request, server_id))
    return [PveVm.model_validate(v, from_attributes=True) for v in found]


@router.post("/{server_id}/vms", status_code=201)
def create_vm(request: Request, server_id: str, body: CreateRequest) -> PveVm:
    activity.about(body.name)
    made = vms.create(_client(request, server_id).on(body.node), NewRemoteVm(**body.model_dump()))
    return PveVm.model_validate(made, from_attributes=True)


@router.delete(VM, status_code=NO_CONTENT)
def delete_vm(request: Request, server_id: str, vmid: int) -> Response:
    vms.delete(*_vm(request, server_id, vmid))
    return Response(status_code=NO_CONTENT)


@router.post(VM + "/power", status_code=NO_CONTENT)
def power(request: Request, server_id: str, vmid: int, body: PowerRequest) -> Response:
    vms.power(*_vm(request, server_id, vmid), body.action)
    return Response(status_code=NO_CONTENT)


@router.post(VM + "/console")
def console(request: Request, server_id: str, vmid: int) -> ConsoleKey:
    """Opens the display on the server; the key goes to the console WebSocket at once."""
    tickets: ConsoleTickets = request.app.state.pve_tickets
    key = tickets.keep(server_id, vms.console(*_vm(request, server_id, vmid)))
    return ConsoleKey(key=key, password="")


@router.get(VM + "/hardware")
def get_hardware(request: Request, server_id: str, vmid: int) -> PveHardware:
    found = devices.get(*_vm(request, server_id, vmid))
    return PveHardware.model_validate(found, from_attributes=True)


@router.put(VM, status_code=NO_CONTENT)
def change_vm(request: Request, server_id: str, vmid: int, body: PveOptionsChange) -> Response:
    wanted = OptionsChange(**body.model_dump(exclude={"digest"}))
    devices.change(*_vm(request, server_id, vmid), body.digest, wanted)
    return Response(status_code=NO_CONTENT)


@router.post(VM + "/disks", status_code=201)
def add_disk(request: Request, server_id: str, vmid: int, body: PveDiskCreate) -> PveDevice:
    vm = _vm(request, server_id, vmid)
    return PveDevice(key=devices.add_disk(*vm, body.digest, body.bus, body.storage, body.size_gib))


@router.put(VM + "/disks/{key}/size", status_code=NO_CONTENT)
def resize_disk(
    request: Request, server_id: str, vmid: int, key: str, body: PveDiskResize
) -> Response:
    devices.resize(*_vm(request, server_id, vmid), body.digest, key, body.size_gib)
    return Response(status_code=NO_CONTENT)


@router.delete(VM + "/drives/{key}", status_code=NO_CONTENT)
def remove_drive(
    request: Request, server_id: str, vmid: int, key: str, digest: str, erase: bool = False
) -> Response:
    devices.remove_drive(*_vm(request, server_id, vmid), digest, key, erase=erase)
    return Response(status_code=NO_CONTENT)


@router.post(VM + "/cdroms", status_code=201)
def add_cdrom(request: Request, server_id: str, vmid: int, body: PveMedia) -> PveDevice:
    vm = _vm(request, server_id, vmid)
    return PveDevice(key=devices.add_cdrom(*vm, body.digest, body.volume))


@router.put(VM + "/cdroms/{key}", status_code=NO_CONTENT)
def set_media(request: Request, server_id: str, vmid: int, key: str, body: PveMedia) -> Response:
    devices.set_media(*_vm(request, server_id, vmid), body.digest, key, body.volume)
    return Response(status_code=NO_CONTENT)


def _nic(body: PveNicChange) -> NicOptions:
    return NicOptions(**body.model_dump(exclude={"digest"}))


@router.post(VM + "/nics", status_code=201)
def add_nic(request: Request, server_id: str, vmid: int, body: PveNicChange) -> PveDevice:
    vm = _vm(request, server_id, vmid)
    return PveDevice(key=devices.add_nic(*vm, body.digest, _nic(body)))


@router.put(VM + "/nics/{key}", status_code=NO_CONTENT)
def update_nic(
    request: Request, server_id: str, vmid: int, key: str, body: PveNicChange
) -> Response:
    devices.update_nic(*_vm(request, server_id, vmid), body.digest, key, _nic(body))
    return Response(status_code=NO_CONTENT)


@router.delete(VM + "/nics/{key}", status_code=NO_CONTENT)
def remove_nic(request: Request, server_id: str, vmid: int, key: str, digest: str) -> Response:
    devices.remove_nic(*_vm(request, server_id, vmid), digest, key)
    return Response(status_code=NO_CONTENT)


class GuestAccount(BaseModel):
    """An account of the guest system, for this request only: it is written nowhere."""

    user: str = Field(min_length=1, max_length=256)
    password: SecretStr = SecretStr("")


class EsxiSendFile(SendFile, GuestAccount):
    pass


class EsxiFetchFile(FetchFile, GuestAccount):
    pass


def _tools(
    request: Request, server_id: str, vmid: int, account: GuestAccount
) -> tuple[str, ToolsGuest]:
    client, vm = _vm(request, server_id, vmid)
    return vm.name, ToolsGuest(client, vm, account.user, account.password.get_secret_value())


def _files_task(request: Request, name: str, job: copies.Job) -> TaskInfo:
    """Without what a cut copy keeps to go on after a restart: the password would be in it."""
    registry: TaskRegistry = request.app.state.tasks
    return task_info(registry.start("guest_files", job, name))


@router.post(VM + "/files/send", status_code=202)
def send_file(request: Request, server_id: str, vmid: int, body: EsxiSendFile) -> TaskInfo:
    """Copy files and folders of this computer into the guest: follow /tasks/{id}."""
    name, guest = _tools(request, server_id, vmid, body)
    paths = [Path(p).expanduser() for p in body.paths]
    job = guest_files.prepare_send(
        guest, paths, body.folder, replace=body.replace, vm=f"{server_id}/{vmid}"
    )
    return _files_task(request, name, job)


@router.post(VM + "/files/fetch", status_code=202)
def fetch_file(request: Request, server_id: str, vmid: int, body: EsxiFetchFile) -> TaskInfo:
    """Copy files of the guest to this computer: follow /tasks/{id}."""
    name, guest = _tools(request, server_id, vmid, body)
    folder = Path(body.folder).expanduser()
    job = guest_files.prepare_fetch(guest, body.paths, folder, vm=f"{server_id}/{vmid}")
    return _files_task(request, name, job)


class GuestText(GuestAccount):
    text: str = Field(min_length=1, max_length=guest_text.MAX_BYTES)


class GuestTextRead(BaseModel):
    text: str


@router.post(VM + "/clipboard/send", status_code=NO_CONTENT)
def send_text(request: Request, server_id: str, vmid: int, body: GuestText) -> Response:
    """Puts a text on the clipboard of the guest."""
    _name, guest = _tools(request, server_id, vmid, body)
    guest_text.put(_vm(request, server_id, vmid)[0], guest, body.text)
    return Response(status_code=NO_CONTENT)


@router.post(VM + "/clipboard/fetch")
def fetch_text(request: Request, server_id: str, vmid: int, body: GuestAccount) -> GuestTextRead:
    """The text on the clipboard of the guest."""
    _name, guest = _tools(request, server_id, vmid, body)
    return GuestTextRead(text=guest_text.get(_vm(request, server_id, vmid)[0], guest))


@router.get(VM + "/guest-tools")
def tools(request: Request, server_id: str, vmid: int) -> GuestToolsInfo:
    found = guest_tools.state(*_vm(request, server_id, vmid))
    return GuestToolsInfo.model_validate(found, from_attributes=True)


@router.post(VM + "/guest-tools")
def insert_tools(request: Request, server_id: str, vmid: int) -> InsertResult:
    """The CD of the server, for Windows."""
    guest_tools.insert(*_vm(request, server_id, vmid))
    return InsertResult(drive="", restart_required=False, installer=None)


@router.post(VM + "/guest-tools/eject")
def eject_tools(request: Request, server_id: str, vmid: int) -> EjectResult:
    guest_tools.eject(*_vm(request, server_id, vmid))
    return EjectResult(drives=[])


@router.get(VM + "/agent")
def agent(request: Request, server_id: str, vmid: int) -> AgentStatus:
    return AgentStatus(responding=guest_tools.responds(*_vm(request, server_id, vmid)))


@router.get(VM + "/snapshots")
def list_snapshots(request: Request, server_id: str, vmid: int) -> list[PveSnapshot]:
    found = vms.snapshots(*_vm(request, server_id, vmid))
    return [PveSnapshot.model_validate(s, from_attributes=True) for s in found]


@router.post(VM + "/snapshots", status_code=202)
def take_snapshot(request: Request, server_id: str, vmid: int, body: PveSnapshotCreate) -> TaskInfo:
    client, vm = _vm(request, server_id, vmid)

    def job(_task: Task) -> dict[str, object]:
        vms.take_snapshot(client, vm, body.name, body.description, memory=body.memory)
        return {"name": body.name}

    return _task(request, "pve_snapshot", job)


@router.post(VM + "/snapshots/{name:path}/revert", status_code=202)
def revert_snapshot(request: Request, server_id: str, vmid: int, name: str) -> TaskInfo:
    client, vm = _vm(request, server_id, vmid)

    def job(_task: Task) -> dict[str, object]:
        vms.on_snapshot(client, vm, name, "revert")
        return {"name": name}

    return _task(request, "pve_snapshot", job)


@router.delete(VM + "/snapshots/{name:path}", status_code=202)
def delete_snapshot(request: Request, server_id: str, vmid: int, name: str) -> TaskInfo:
    client, vm = _vm(request, server_id, vmid)

    def job(_task: Task) -> dict[str, object]:
        vms.on_snapshot(client, vm, name, "delete")
        return {"name": name}

    return _task(request, "pve_snapshot", job)


@router.get(VM + "/migration")
def migration(request: Request, server_id: str, vmid: int) -> PveMigration:
    """The other hosts of a vCenter server a VM can go to."""
    found = vcenter.plan(*_vm(request, server_id, vmid))
    return PveMigration.model_validate(found, from_attributes=True)


@router.post(VM + "/migrate", status_code=202)
def migrate_vm(request: Request, server_id: str, vmid: int, body: MigrateRequest) -> TaskInfo:
    """To another host, running or not: follow /tasks/{id}."""
    client, vm = _vm(request, server_id, vmid)
    activity.about(vm.name)

    def job(task: Task) -> dict[str, object]:
        vcenter.move(client, vm, body.node, body.storage, task)
        return {"node": body.node, "name": vm.name}

    return _task(request, "pve_migrate", job)


# Copies


@router.post("/{server_id}/vms/{vmid}/download", status_code=202)
def download(
    ctx: Context, request: Request, server_id: str, vmid: int, body: DownloadRequest
) -> TaskInfo:
    """Copy a VM of the server to this computer: follow /tasks/{id}."""
    source = copies.from_server(ctx, request, server_id, vmid, body.accepted_key, body)

    def build(cut: Leftovers | None) -> copies.Job:
        return to_computer(
            source,
            ctx.backend,
            ctx.config,
            name=body.name,
            folder=body.folder,
            network=body.network,
            cut=cut,
        )

    return copies.start(request, "pve_download", body, body.name, build)


@router.post("/{server_id}/vms/{vmid}/transfer", status_code=202)
def transfer_vm(
    ctx: Context, request: Request, server_id: str, vmid: int, body: TransferRequest
) -> TaskInfo:
    """Copy a VM of the server to another server: follow /tasks/{id}."""
    source = copies.from_server(ctx, request, server_id, vmid, body.accepted_key, body)
    there = body.model_dump(include={"node", "storage", "bridge", "name", "accepted_key"})
    return copies.start(
        request,
        "pve_transfer",
        body,
        body.name,
        lambda _cut: copies.into_server(ctx, request, source, body.server, **there),
    )


@router.post("/{server_id}/upload", status_code=202)
def upload(ctx: Context, request: Request, server_id: str, body: UploadRequest) -> TaskInfo:
    """Copy a VM of this computer to the server: follow /tasks/{id}."""
    source = from_computer(ctx.backend, body.uuid, live=body.live, snapshots=body.snapshots)
    there = body.model_dump(include={"node", "storage", "bridge", "name", "accepted_key"})
    return copies.start(
        request,
        "pve_upload",
        body,
        body.name,
        lambda _cut: copies.into_server(ctx, request, source, server_id, **there),
        vm=body.uuid,
    )
