"""Proxmox VE servers, their VMs, and copies to and from them (owner only)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from ..context import Context
from ..errors import ApiException
from ..pve import migrate, pdm, transfer
from ..pve import node as nodes
from ..pve import vms as remote
from ..pve.pdm import PdmServers, split
from ..pve.servers import MANAGED_PREFIX, Connections, Server, Servers
from ..services import activity
from ..services.copies import from_computer, to_computer
from ..services.tasks import Task, TaskRegistry
from ..services.unfinished import Leftovers
from . import copies, keyring
from .clone import TaskInfo, task_info
from .vms import DisplayName, VmName

router = APIRouter(prefix="/pve", tags=["pve"])

Bus = Literal["scsi", "virtio", "sata", "ide"]
Nic = Literal["virtio", "e1000", "e1000e", "rtl8139", "vmxnet3"]
OsType = Literal["l26", "win11", "win10", "win8", "win7", "other"]


class PveServer(BaseModel):
    id: str
    host: str
    port: int
    username: str
    # How the person calls it; empty: by its address.
    name: str = ""
    connected: bool
    # Its password is in the keyring of the system.
    saved: bool = False
    # What manages several servers: their VMs are shown with each of them.
    manager: Literal["", "vcenter", "pdm"] = ""
    # The manager it is reached through.
    through: str = ""
    # The hosts of a vCenter server, or where a server reached through a manager answers.
    hosts: list[str] = []


class PveTag(BaseModel):
    name: str
    color: str
    text: str


class PveVm(BaseModel):
    vmid: int
    name: str
    node: str
    state: remote.State
    template: bool
    vcpus: int
    memory_mib: int
    container: bool = False
    # Why the server holds it ("clone", "backup"...), empty when it does not.
    lock: str = ""
    tags: list[PveTag] = []
    # Its cluster has another node it could go to.
    movable: bool = False


class PveDisk(BaseModel):
    key: str
    volume: str
    size: str


class PveVmDetails(BaseModel):
    vm: PveVm
    sockets: int
    cores: int
    ostype: str
    uefi: bool
    tpm: bool
    clipboard: bool
    notes: str
    digest: str
    disks: list[PveDisk]
    bridges: list[str]


class PveStorage(BaseModel):
    name: str
    content: list[str]
    free: int
    total: int


class PveNode(BaseModel):
    storages: list[PveStorage]
    bridges: list[str]
    isos: list[str]
    cpus: int
    memory_mib: int
    pools: list[str]
    cpu_models: list[str]
    next_id: int


class ConnectRequest(BaseModel):
    host: str = Field(max_length=255)
    port: int = Field(default=8006, ge=1, le=65535)
    username: str = Field(max_length=128)
    # Empty: the one the keyring holds for this server.
    password: str = Field(default="", max_length=1024)
    # Keep it in the keyring of the system, or no longer; None: as it was.
    remember: bool | None = None
    otp: str | None = Field(default=None, max_length=64)
    # The certificate the user was shown and accepted.
    accepted_fingerprint: str | None = None
    # The server of the list to sign in to again, with this account or another one.
    server: str | None = Field(default=None, max_length=64)


class ServerName(BaseModel):
    """How the person calls a server; empty: by its address."""

    name: DisplayName


class PowerRequest(BaseModel):
    action: remote.Power


class LockRequest(BaseModel):
    locked: bool


class PveCloneRequest(BaseModel):
    name: str
    full: bool = True
    # None: the next free number.
    vmid: int | None = Field(default=None, ge=100, le=999999999)
    # None: where the disks are now. Only for a full copy.
    storage: str | None = None
    pool: str | None = None


class PveTarget(BaseModel):
    node: str
    storages: list[PveStorage]
    # Storages of the VM that this node lacks: one of its own is needed.
    missing: list[str]


class PveMigration(BaseModel):
    targets: list[PveTarget]
    # Bytes copied with it, from the storages of its node.
    local_size: int
    # What keeps it on its node: empty when it can go.
    held_by: list[str]


class MigrateRequest(BaseModel):
    node: str = Field(max_length=64)
    # Where its disks go; null: storages of the same name.
    storage: str | None = Field(default=None, max_length=100)


class ManagerConnect(ConnectRequest):
    port: int = Field(default=pdm.DEFAULT_PORT, ge=1, le=65535)


class RemoteMigrateRequest(BaseModel):
    """To another server of the same Datacenter Manager."""

    server: str = Field(max_length=100)
    storage: str = Field(max_length=100)
    bridge: str = Field(max_length=100)
    # The VM stays here too, off.
    keep: bool = False


class CreateRequest(BaseModel):
    node: str
    name: str
    ostype: OsType = "l26"
    memory_mib: int = Field(ge=16)
    cores: int = Field(ge=1, le=512)
    storage: str
    disk_gib: int = Field(ge=1, le=65536)
    bus: Bus = "scsi"
    bridge: str | None = None
    nic_model: Nic = "virtio"
    iso: str | None = None
    uefi: bool = False
    secure_boot: bool = False
    tpm: bool = False
    start: bool = False
    # None: the next free number.
    vmid: int | None = Field(default=None, ge=100, le=999999999)
    pool: str | None = None
    sockets: int = Field(default=1, ge=1, le=16)
    cpu: str = "x86-64-v2-AES"
    machine: Literal["q35", "i440fx"] = "q35"
    display: str = "std"
    disk_format: Literal["raw", "qcow2"] | None = None
    discard: bool = False
    ssd: bool = False
    vlan: int | None = Field(default=None, ge=1, le=4094)
    firewall: bool = False
    agent: bool = True
    autostart: bool = False
    tags: list[str] = Field(default_factory=list)
    notes: str = Field(default="", max_length=8192)


class DownloadRequest(copies.How):
    name: VmName
    folder: str = ""
    network: str | None = None
    # The SSH key the user was shown and accepted.
    accepted_key: str | None = None


class UploadRequest(copies.How):
    uuid: str
    node: str
    storage: str
    bridge: str | None = None
    name: str
    # The SSH key of the server, shown and accepted.
    accepted_key: str | None = None


class TransferRequest(copies.How):
    # The server it goes to, one we are connected to.
    server: str
    node: str
    storage: str
    bridge: str | None = None
    name: str
    # The SSH key of one of the servers, shown and accepted.
    accepted_key: str | None = None


class ConsoleKey(BaseModel):
    key: str
    password: str


def _servers(request: Request) -> Servers:
    servers: Servers = request.app.state.pve_servers
    return servers


def _managers(request: Request) -> PdmServers:
    managers: PdmServers = request.app.state.pdm_servers
    return managers


def _kept_in(request: Request, server_id: str) -> Connections[Any]:
    """Where a server of the list, or a manager, is remembered."""
    managed = server_id.startswith(MANAGED_PREFIX)
    return _managers(request) if managed else _servers(request)


def signed_in(servers: Connections[Any], body: ConnectRequest) -> Server:
    who = body.host, body.port, body.username

    def connect(password: str) -> Server:
        return servers.connect(
            *who,
            password,
            otp=body.otp,
            accepted=body.accepted_fingerprint,
            instead=body.server,
        )

    known, remember = servers.known(*who), body.remember
    if known is None and body.server is not None:
        remember = bool(remember)  # the password kept is the one of the account before
    return keyring.sign_in(known, body.password, remember, connect, servers.mark_saved)


def forgotten(servers: Connections[Any], server_id: str) -> None:
    for server in servers.all():
        if server.id == server_id:
            keyring.forget(server)
    servers.forget(server_id)


def shown_server(servers: Connections[Any], server: Server) -> PveServer:
    return PveServer(
        id=server.id,
        host=server.host,
        port=server.port,
        username=server.username,
        name=server.name,
        connected=servers.connected(server.id),
        saved=server.saved,
        manager="vcenter" if server.vcenter else "",
        hosts=list(server.members) if server.vcenter else [],
    )


def shown_manager(managers: PdmServers, manager: Server) -> PveServer:
    return shown_server(managers, manager).model_copy(update={"manager": "pdm"})


def _vm(vm: remote.RemoteVm) -> PveVm:
    return PveVm.model_validate(vm, from_attributes=True)


# Every route below waits for the network: plain functions, run in threads.


@router.get("/servers")
def list_servers(request: Request) -> list[PveServer]:
    servers, managers = _servers(request), _managers(request)
    found = [shown_server(servers, s) for s in servers.all()]
    listed = list(managers.remotes())
    for manager in managers.all():
        shown = shown_manager(managers, manager)
        found.append(shown)
        found += [
            shown.model_copy(
                update={
                    "id": f"{manager.id}.{name}",
                    "name": name,
                    "manager": "",
                    "through": manager.id,
                    "saved": False,
                    "hosts": addresses,
                }
            )
            for owner, name, addresses in listed
            if owner == manager.id
        ]
    return found


@router.post("/servers", status_code=201)
def connect(request: Request, body: ConnectRequest) -> PveServer:
    servers = _servers(request)
    activity.about(body.host)
    server = signed_in(servers, body)
    client = servers.client(server.id)
    copies.clean_later(request, server.host, lambda: transfer.clean(client))
    return shown_server(servers, server)


@router.post("/managers", status_code=201)
def connect_manager(request: Request, body: ManagerConnect) -> PveServer:
    """Sign in to a Proxmox Datacenter Manager: its servers join the list."""
    managers = _managers(request)
    activity.about(body.host)
    return shown_manager(managers, signed_in(managers, body))


@router.post("/servers/{server_id}/disconnect", status_code=204)
def disconnect(request: Request, server_id: str) -> Response:
    _kept_in(request, server_id).disconnect(split(server_id)[0])
    return Response(status_code=204)


@router.patch("/servers/{server_id}", status_code=204)
def rename(request: Request, server_id: str, body: ServerName) -> Response:
    _kept_in(request, server_id).rename(server_id, body.name)
    return Response(status_code=204)


@router.delete("/servers/{server_id}", status_code=204)
def forget(request: Request, server_id: str) -> Response:
    forgotten(_kept_in(request, server_id), server_id)
    return Response(status_code=204)


@router.get("/servers/{server_id}/vms")
def list_vms(request: Request, server_id: str) -> list[PveVm]:
    servers = _servers(request)
    try:
        return [_vm(v) for v in remote.list_vms(servers.client(server_id))]
    except ApiException as exc:
        if exc.code == "pve.signed_out":
            _kept_in(request, server_id).disconnect(
                split(server_id)[0]
            )  # shown as such: only the person can sign in again
        raise


@router.get("/servers/{server_id}/nodes")
def list_nodes(request: Request, server_id: str) -> list[str]:
    return remote.nodes(_servers(request).client(server_id))


@router.get("/servers/{server_id}/nodes/{node}")
def node_resources(request: Request, server_id: str, node: str) -> PveNode:
    found = remote.resources(_servers(request).client(server_id), remote.check_id(node))
    return PveNode(
        storages=[
            PveStorage(name=s.name, content=s.content, free=s.free, total=s.total)
            for s in found.storages
        ],
        bridges=found.bridges,
        isos=found.isos,
        cpus=found.cpus,
        memory_mib=found.memory_mib,
        pools=found.pools,
        cpu_models=found.cpu_models,
        next_id=found.next_id,
    )


@router.post("/servers/{server_id}/vms", status_code=201)
def create_vm(request: Request, server_id: str, body: CreateRequest) -> PveVm:
    activity.about(body.name)
    client = _servers(request).client(server_id)
    vmid, task = remote.create(client, remote.NewRemoteVm(**body.model_dump()))
    client.wait(task)
    return _vm(remote.find(client, vmid))


@router.get("/servers/{server_id}/vms/{vmid}")
def vm_details(request: Request, server_id: str, vmid: int) -> PveVmDetails:
    client = _servers(request).client(server_id)
    vm = remote.find(client, vmid)
    config = remote.config_of(client, vm)
    return PveVmDetails(
        vm=_vm(vm),
        sockets=config.sockets,
        cores=config.cores,
        ostype=config.ostype,
        uefi=config.uefi,
        tpm=config.tpm,
        clipboard=config.clipboard,
        notes=config.notes,
        digest=config.digest,
        disks=[PveDisk(key=d.key, volume=d.volume, size=d.size) for d in config.disks],
        bridges=[bridge for _model, bridge in config.nics],
    )


@router.delete("/servers/{server_id}/vms/{vmid}", status_code=204)
def delete_vm(request: Request, server_id: str, vmid: int) -> Response:
    client = _servers(request).client(server_id)
    client.wait(remote.delete(client, remote.find(client, vmid, containers=True)))
    return Response(status_code=204)


@router.post("/servers/{server_id}/vms/{vmid}/power", status_code=204)
def power(request: Request, server_id: str, vmid: int, body: PowerRequest) -> Response:
    client = _servers(request).client(server_id)
    task = remote.power(client, remote.find(client, vmid, containers=True), body.action)
    if body.action != "shutdown":  # the guest takes its time, or ignores it
        client.wait(task)
    return Response(status_code=204)


@router.post("/servers/{server_id}/vms/{vmid}/clipboard", status_code=204)
def enable_clipboard(request: Request, server_id: str, vmid: int) -> Response:
    client = _servers(request).client(server_id)
    remote.enable_clipboard(client, remote.find(client, vmid))
    return Response(status_code=204)


@router.put("/servers/{server_id}/vms/{vmid}/lock", status_code=204)
def lock(request: Request, server_id: str, vmid: int, body: LockRequest) -> Response:
    client = _servers(request).client(server_id)
    remote.set_lock(client, remote.find(client, vmid), body.locked)
    return Response(status_code=204)


@router.post("/servers/{server_id}/vms/{vmid}/template", status_code=204)
def make_template(request: Request, server_id: str, vmid: int) -> Response:
    client = _servers(request).client(server_id)
    client.wait(remote.make_template(client, remote.find(client, vmid)))
    return Response(status_code=204)


@router.post("/servers/{server_id}/vms/{vmid}/clone", status_code=202)
def clone_vm(request: Request, server_id: str, vmid: int, body: PveCloneRequest) -> TaskInfo:
    client = _servers(request).client(server_id)
    activity.about(body.name)
    new, upid = remote.clone(
        client,
        remote.find(client, vmid),
        body.name,
        full=body.full,
        vmid=body.vmid,
        storage=body.storage,
        pool=body.pool,
    )

    def job(task: Task) -> dict[str, object]:
        nodes.follow(client, upid, task, body.name)
        return {"vmid": new, "name": body.name}

    registry: TaskRegistry = request.app.state.tasks
    return task_info(registry.start("pve_clone", job))


@router.get("/servers/{server_id}/vms/{vmid}/migration")
def migration(request: Request, server_id: str, vmid: int) -> PveMigration:
    """The nodes a VM can go to, and what stands in the way."""
    client = _servers(request).client(server_id)
    found = migrate.plan(client, remote.find(client, vmid))
    return PveMigration.model_validate(found, from_attributes=True)


@router.post("/servers/{server_id}/vms/{vmid}/migrate", status_code=202)
def migrate_vm(request: Request, server_id: str, vmid: int, body: MigrateRequest) -> TaskInfo:
    """To another node of the cluster, running or not: follow /tasks/{id}."""
    client = _servers(request).client(server_id)
    vm = remote.find(client, vmid)
    activity.about(vm.name)
    upid = migrate.start(client, vm, body.node, body.storage)

    def job(task: Task) -> dict[str, object]:
        nodes.follow(client, upid, task, vm.name)
        return {"node": body.node, "name": vm.name}

    registry: TaskRegistry = request.app.state.tasks
    return task_info(registry.start("pve_migrate", job))


@router.post("/servers/{server_id}/vms/{vmid}/remote-migrate", status_code=202)
def migrate_elsewhere(
    request: Request, server_id: str, vmid: int, body: RemoteMigrateRequest
) -> TaskInfo:
    """To another server of the same manager, running or not: follow /tasks/{id}."""
    servers = _servers(request)
    source, target = servers.client(server_id), servers.client(body.server)

    def job(task: Task) -> dict[str, object]:
        return pdm.move(
            source, vmid, target, task, storage=body.storage, bridge=body.bridge, keep=body.keep
        )

    registry: TaskRegistry = request.app.state.tasks
    return task_info(registry.start("pve_migrate", job))


@router.post("/servers/{server_id}/vms/{vmid}/console")
def console(request: Request, server_id: str, vmid: int) -> ConsoleKey:
    """Opens the display on the server; the key goes to the console WebSocket at once."""
    client = _servers(request).client(server_id)
    tickets: remote.ConsoleTickets = request.app.state.pve_tickets
    key, password = tickets.open(client, server_id, remote.find(client, vmid))
    return ConsoleKey(key=key, password=password)


@router.post("/servers/{server_id}/vms/{vmid}/download", status_code=202)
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


@router.post("/servers/{server_id}/vms/{vmid}/transfer", status_code=202)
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


@router.post("/servers/{server_id}/upload", status_code=202)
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
