"""Tools > Scripts (F-133): the library of scripts, and running them in VMs.

A script runs as the administrator of the guest: all of this is the owner's.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field, SecretStr

from ..context import Context
from ..errors import ApiException
from ..esxi import vms as esxi_vms
from ..esxi.client import EsxiClient
from ..esxi.guest import ToolsGuest
from ..esxi.servers import EsxiServers
from ..pve import vms as pve_vms
from ..pve.client import PveClient
from ..pve.guest_files import RemoteFiles
from ..pve.servers import Servers
from ..services import activity
from ..services.guest_files import GuestFiles
from ..services.scripts import Script, ScriptContent, Scripts, run_script, split_arguments
from ..services.tasks import Task, TaskRegistry
from .clone import TaskInfo, task_info
from .guest import guest_agent

router = APIRouter(prefix="/scripts", tags=["scripts"])
Where = Literal["local", "pve", "esxi"]


class ScriptTarget(BaseModel):
    where: Where
    # The id of the server; "" for this computer.
    server: str = Field(default="", max_length=100)
    # The uuid of a local VM, the number of one of a server.
    vm: str = Field(max_length=100)


class ScriptVm(ScriptTarget):
    name: str
    # The name of the server; "" for this computer.
    server_name: str
    running: bool


class ScriptVms(BaseModel):
    vms: list[ScriptVm]
    # The servers that did not answer.
    silent: list[str]


class ScriptRun(BaseModel):
    target: ScriptTarget
    arguments: str = Field(default="", max_length=2000)
    # An account of the guest: only an ESXi server asks for one. Never kept.
    user: str = Field(default="", max_length=256)
    password: SecretStr = SecretStr("")


def _library(request: Request) -> Scripts:
    scripts: Scripts = request.app.state.scripts
    return scripts


@router.get("")
def list_scripts(request: Request) -> list[Script]:
    return _library(request).all()


@router.post("", status_code=201)
def add_script(request: Request, body: ScriptContent) -> Script:
    activity.about(body.name)
    return _library(request).add(body)


@router.get("/vms")
def list_targets(ctx: Context, request: Request) -> ScriptVms:
    """The VMs a script may run in: here, and on the servers one is connected to."""
    found = [
        ScriptVm(
            where="local", vm=v.uuid, name=v.name, server_name="", running=v.state == "running"
        )
        for v in ctx.backend.vms.summaries()
    ]
    pve: Servers = request.app.state.pve_servers
    esxi: EsxiServers = request.app.state.esxi_servers
    asked: list[tuple[Where, str, str, PveClient | EsxiClient]] = [
        ("pve", s.id, s.name or s.host, pve.client(s.id)) for s in pve.all() if pve.connected(s.id)
    ]
    asked += [
        ("esxi", s.id, s.name or s.host, esxi.client(s.id))
        for s in esxi.all()
        if esxi.connected(s.id)
    ]
    silent: list[str] = []

    def ask(one: tuple[Where, str, str, PveClient | EsxiClient]) -> list[ScriptVm]:
        where, server, name, client = one
        try:
            if isinstance(client, EsxiClient):
                vms = esxi_vms.list_vms(client)
            else:
                vms = [v for v in pve_vms.list_vms(client) if not v.container]
        except ApiException:
            silent.append(name)
            return []
        return [
            ScriptVm(
                where=where,
                server=server,
                vm=str(v.vmid),
                name=v.name,
                server_name=name,
                running=v.state == "running",
            )
            for v in vms
            if not v.template
        ]

    if asked:
        with ThreadPoolExecutor(min(8, len(asked))) as pool:
            for vms in pool.map(ask, asked):
                found += vms
    return ScriptVms(vms=found, silent=silent)


@router.put("/{script_id}")
def change_script(request: Request, script_id: str, body: ScriptContent) -> Script:
    activity.about(body.name)
    return _library(request).change(script_id, body)


@router.delete("/{script_id}", status_code=204)
def delete_script(request: Request, script_id: str) -> Response:
    activity.about(_library(request).get(script_id).name)
    _library(request).remove(script_id)
    return Response(status_code=204)


def _number(vm: str) -> int:
    if not (vm.isascii() and vm.isdigit()):
        raise ApiException(422, "request.invalid", "vm")
    return int(vm)


def _guest(ctx: Context, request: Request, body: ScriptRun) -> tuple[str, GuestFiles]:
    """The name of the VM, and the way into its guest."""
    target = body.target
    if target.where == "local":
        return ctx.backend.vms.record(target.vm).summary.name, guest_agent(ctx, target.vm)
    if target.where == "pve":
        client: PveClient = request.app.state.pve_servers.client(target.server)
        vm = pve_vms.find(client, _number(target.vm))
        return vm.name, RemoteFiles(client, vm)
    server: EsxiClient = request.app.state.esxi_servers.client(target.server)
    there = esxi_vms.find(server, _number(target.vm))
    if not body.user:
        raise ApiException(422, "guest.login_needed", there.name)
    return there.name, ToolsGuest(
        server.on(there.node), there, body.user, body.password.get_secret_value()
    )


@router.post("/{script_id}/run", status_code=202)
def run(ctx: Context, request: Request, script_id: str, body: ScriptRun) -> TaskInfo:
    """In one VM: its output comes with the task, while it runs and at its end."""
    script = _library(request).get(script_id)
    arguments = split_arguments(body.arguments, script.language)
    name, guest = _guest(ctx, request, body)
    activity.about(f"{script.name}: {name}")

    def work(task: Task) -> dict[str, object]:
        return run_script(guest, script, arguments, task)

    tasks: TaskRegistry = request.app.state.tasks
    return task_info(tasks.start("script", work, f"{script.name}: {name}"))
