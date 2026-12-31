"""Tools > Plugins (F-134), and the servers of the types they bring.

Owner only: a plugin has every right of the account.
"""

from __future__ import annotations

from functools import partial
from typing import Any, Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ..context import Context
from ..errors import ApiException
from ..esxi import vms as esxi_vms
from ..esxi.servers import EsxiServers
from ..plugin_api import LocalVm, Place, Server, ServerKind, ServerState, Session, Vm
from ..pve import vms as pve_vms
from ..pve.servers import Connections, Servers
from ..security_headers import PLUGIN_PAGES
from ..services import activity, plugins
from ..services.plugins import Plugins
from ..services.tasks import Task, TaskRegistry
from . import plugin_details
from .clone import TaskInfo, task_info
from .guest import guest_agent
from .pve import (
    ConnectRequest,
    PowerRequest,
    PveServer,
    PveVm,
    ServerName,
    forgotten,
    shown_server,
    signed_in,
)

router = APIRouter(prefix="/plugins", tags=["plugins"])


class PluginServerType(BaseModel):
    name: str
    port: int
    username: str
    actions: list[str]
    password: bool


class PluginServerAction(BaseModel):
    """Offered where each list that is not empty holds the server, or the VM."""

    name: str
    on: Literal["server", "vm"]
    kinds: list[str]
    servers: list[str]
    states: list[str]
    confirm: str
    button: bool


class PluginWindow(BaseModel):
    """A page of the plugin; offered as an action is."""

    name: str
    on: Literal["app", "vm", "server", "server_vm"]
    # The menu it is in; empty: Tools.
    menu: str
    button: bool
    width: int
    height: int
    kinds: list[str]
    servers: list[str]
    states: list[str]


class PluginInfo(BaseModel):
    id: str
    name: str
    version: str
    description: str
    author: str
    # changed: its files are not the ones that were allowed.
    status: Literal["off", "on", "changed", "failed", "unusable"]
    error: str
    # Of its files, to give back when it is allowed.
    digest: str
    server_type: PluginServerType | None
    vm_actions: list[str]
    server_actions: list[PluginServerAction]
    windows: list[PluginWindow]


class PluginList(BaseModel):
    folder: str
    plugins: list[PluginInfo]


class PluginAllow(BaseModel):
    digest: str = Field(max_length=64)


class PluginConnect(ConnectRequest):
    plugin: str = Field(max_length=40)
    port: int = Field(ge=1, le=65535)


class PluginAction(BaseModel):
    uuid: str = Field(max_length=100)


class PluginServerActionRun(BaseModel):
    server: str = Field(max_length=100)
    # None: on the server itself.
    vmid: int | None = None
    # Only the interface, which asks it all the time, knows that it stopped answering.
    unreachable: bool = False


class PluginPlace(BaseModel):
    """What a window is on: a VM of this computer, a server or one of its VMs, or nothing."""

    uuid: str | None = Field(default=None, max_length=100)
    server: str | None = Field(default=None, max_length=100)
    vmid: int | None = None
    unreachable: bool = False


class PluginQuestion(BaseModel):
    place: PluginPlace
    data: Any = None


class PluginPage(BaseModel):
    # Of its page, on the address of the interface.
    path: str


class PluginAnswer(BaseModel):
    answer: Any


def _plugins(request: Request) -> Plugins:
    found: Plugins = request.app.state.plugins
    return found


def _info(plugin: plugins.Plugin) -> PluginInfo:
    manifest, kind = plugin.manifest, plugin.api.server_type
    return PluginInfo(
        id=plugin.id,
        name=manifest.name if manifest else plugin.id,
        version=manifest.version if manifest else "",
        description=manifest.description if manifest else "",
        author=manifest.author if manifest else "",
        status=plugin.status,
        error=plugin.error,
        digest=plugin.digest,
        server_type=PluginServerType(
            name=kind.name,
            port=kind.port,
            username=kind.username,
            actions=list(kind.actions),
            password=kind.password,
        )
        if kind
        else None,
        vm_actions=[name for name, _action in plugin.api.actions],
        server_actions=[
            PluginServerAction.model_validate(action, from_attributes=True)
            for action in plugin.api.server_actions
        ],
        windows=[
            PluginWindow.model_validate(window, from_attributes=True)
            for window in plugin.api.windows
        ],
    )


@router.get("")
def list_plugins(request: Request) -> PluginList:
    found = _plugins(request)
    return PluginList(folder=str(found.folder), plugins=[_info(p) for p in found.all()])


@router.post("", status_code=201)
async def add_plugin(request: Request) -> PluginInfo:
    """The ZIP file as the body. What it holds stays off until it is allowed."""
    data = bytearray()
    async for block in request.stream():
        data += block
        if len(data) > plugins.MAX_SIZE:
            raise ApiException(413, "plugin.unusable", "too large")
    plugin = await run_in_threadpool(_plugins(request).add, bytes(data))
    activity.about(plugin.id)
    return _info(plugin)


# The servers of their types: the same shapes as the others.


@router.get("/servers")
def list_servers(request: Request) -> list[PveServer]:
    types = _plugins(request).server_types()
    return [shown_server(s, server) for s in types.values() for server in s.all()]


@router.post("/servers", status_code=201)
def connect(request: Request, body: PluginConnect) -> PveServer:
    servers = _plugins(request).servers(body.plugin)
    activity.about(body.host)
    if not servers.kind.password:
        server = servers.connect(
            body.host,
            body.port,
            body.username,
            "",
            accepted=body.accepted_fingerprint,
            instead=body.server,
        )
        return shown_server(servers, server)
    return shown_server(servers, signed_in(servers, body))


@router.post("/servers/{server_id}/disconnect", status_code=204)
def disconnect(request: Request, server_id: str) -> Response:
    _plugins(request).servers_of(server_id).disconnect(server_id)
    return Response(status_code=204)


@router.patch("/servers/{server_id}", status_code=204)
def rename(request: Request, server_id: str, body: ServerName) -> Response:
    _plugins(request).servers_of(server_id).rename(server_id, body.name)
    return Response(status_code=204)


@router.delete("/servers/{server_id}", status_code=204)
def forget(request: Request, server_id: str) -> Response:
    forgotten(_plugins(request).servers_of(server_id), server_id)
    return Response(status_code=204)


@router.get("/servers/{server_id}/vms")
def list_vms(request: Request, server_id: str) -> list[PveVm]:
    session = _plugins(request).servers_of(server_id).client(server_id)
    return [
        PveVm(
            vmid=number,
            name=vm.name,
            node=vm.node,
            state=vm.state,
            template=False,
            vcpus=vm.vcpus,
            memory_mib=vm.memory_mib,
        )
        for number, vm in session.vms()
    ]


@router.post("/servers/{server_id}/vms/{vmid}/power", status_code=204)
def power(request: Request, server_id: str, vmid: int, body: PowerRequest) -> Response:
    _plugins(request).servers_of(server_id).client(server_id).power(vmid, body.action)
    return Response(status_code=204)


# One plugin


@router.post("/{plugin_id}/allow")
def allow(request: Request, plugin_id: str, body: PluginAllow) -> PluginInfo:
    return _info(_plugins(request).allow(plugin_id, body.digest))


@router.post("/{plugin_id}/refuse", status_code=204)
def refuse(request: Request, plugin_id: str) -> Response:
    _plugins(request).refuse(plugin_id)
    return Response(status_code=204)


@router.delete("/{plugin_id}", status_code=204)
def remove(request: Request, plugin_id: str) -> Response:
    _plugins(request).remove(plugin_id)
    return Response(status_code=204)


@router.post("/{plugin_id}/actions/{number}", status_code=202)
def act(
    ctx: Context, request: Request, plugin_id: str, number: int, body: PluginAction
) -> TaskInfo:
    """An action of a plugin, on a VM of this computer; its answer is in the result."""
    vm = _local_vm(ctx, body.uuid)
    found = _plugins(request)

    def work(_task: Task) -> dict[str, object]:
        return {"message": found.act(plugin_id, number, vm)}

    tasks: TaskRegistry = request.app.state.tasks
    return task_info(tasks.start("plugin", work, vm.name))


def _local_vm(ctx: Context, uuid: str) -> LocalVm:
    summary = ctx.backend.vms.record(uuid).summary
    return LocalVm(
        summary.uuid,
        summary.name,
        summary.state,
        lambda command: guest_agent(ctx, uuid).run(command),
        lambda: plugin_details.local(ctx, uuid),
    )


def _of_server(
    request: Request, plugin_id: str, body: PluginServerActionRun
) -> tuple[Server, Vm | None]:
    """What the action is told of the server, and of its VM when it is on one."""
    found, state = _plugins(request), request.app.state
    pve: Servers = state.pve_servers
    esxi: EsxiServers = state.esxi_servers
    servers: Connections[Any]
    kind: ServerKind
    if body.server.startswith(plugins.PREFIX):
        servers, kind = found.servers_of(body.server), "plugin"
    elif body.server.startswith(EsxiServers.ID_PREFIX):
        servers, kind = esxi, "esxi"
    else:
        servers, kind = pve, "proxmox"
    known = servers.server(body.server)
    connected = servers.connected(known.id)
    status: ServerState = "disconnected"
    if connected:
        status = "unreachable" if body.unreachable else "connected"
    session: Session | None = None
    if connected and kind == "plugin" and servers is found.server_types().get(plugin_id):
        session = found.servers(plugin_id).client(known.id).session
    server = Server(
        known.id,
        known.name or known.host,
        known.host,
        known.port,
        known.username,
        kind,
        status,
        pve.client(known.id).request if connected and kind == "proxmox" else None,
        session,
    )
    if body.vmid is None:
        return server, None
    if kind == "plugin":
        return server, found.servers_of(known.id).client(known.id).vm(body.vmid)
    if kind == "esxi":
        there = esxi_vms.find(esxi.client(known.id), body.vmid)
        look = partial(plugin_details.esxi, esxi.client(known.id), there)
    else:
        there = pve_vms.find(pve.client(known.id), body.vmid)
        look = partial(plugin_details.pve, pve.client(known.id), there)
    return server, Vm(
        str(there.vmid), there.name, there.state, there.vcpus, there.memory_mib, there.node, look
    )


@router.post("/{plugin_id}/server-actions/{number}", status_code=202)
def act_on_server(
    request: Request, plugin_id: str, number: int, body: PluginServerActionRun
) -> TaskInfo:
    """An action of a plugin, on a server or one of its VMs; its answer is in the result."""
    found = _plugins(request)
    server, vm = _of_server(request, plugin_id, body)

    def work(_task: Task) -> dict[str, object]:
        return {"message": found.act_on_server(plugin_id, number, server, vm)}

    tasks: TaskRegistry = request.app.state.tasks
    return task_info(tasks.start("plugin", work, vm.name if vm else server.name))


def _place(ctx: Context, request: Request, plugin_id: str, asked: PluginPlace) -> Place:
    if asked.server is not None:
        run = PluginServerActionRun(
            server=asked.server, vmid=asked.vmid, unreachable=asked.unreachable
        )
        server, vm = _of_server(request, plugin_id, run)
        return Place(vm, server)
    return Place(_local_vm(ctx, asked.uuid)) if asked.uuid is not None else Place()


@router.post("/{plugin_id}/windows/{number}")
def open_window(
    ctx: Context, request: Request, plugin_id: str, number: int, body: PluginPlace
) -> PluginPage:
    """Where the page of a window of a plugin is, until KVM Studio ends."""
    place = _place(ctx, request, plugin_id, body)
    key, name = _plugins(request).open_window(plugin_id, number, place)
    return PluginPage(path=f"{PLUGIN_PAGES}{key}/{name}")


@router.post("/{plugin_id}/windows/{number}/ask")
def ask(
    ctx: Context, request: Request, plugin_id: str, number: int, body: PluginQuestion
) -> PluginAnswer:
    """What the page of a window asks the code of its plugin."""
    place = _place(ctx, request, plugin_id, body.place)
    return PluginAnswer(answer=_plugins(request).ask(plugin_id, number, place, body.data))
