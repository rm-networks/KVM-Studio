"""Tools > Plugins (F-134), and the servers of the types they bring.

Owner only: a plugin has every right of the account.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ..context import Context
from ..errors import ApiException
from ..plugin_api import LocalVm
from ..services import activity, plugins
from ..services.plugins import Plugins
from ..services.tasks import Task, TaskRegistry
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
    summary = ctx.backend.vms.record(body.uuid).summary
    vm = LocalVm(
        summary.uuid,
        summary.name,
        summary.state,
        lambda command: guest_agent(ctx, body.uuid).run(command),
    )
    found = _plugins(request)

    def work(_task: Task) -> dict[str, object]:
        return {"message": found.act(plugin_id, number, vm)}

    tasks: TaskRegistry = request.app.state.tasks
    return task_info(tasks.start("plugin", work, summary.name))
