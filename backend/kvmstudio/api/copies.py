"""Where a copy comes from and where it goes, by the identifiers of the interface."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import Request

from ..context import Context
from ..esxi import transfer as esxi_transfer
from ..esxi.client import EsxiServers
from ..pve import transfer as pve_transfer
from ..pve.servers import Servers
from ..services import copies
from ..services.tasks import Task, TaskRegistry
from .clone import TaskInfo, task_info

Job = Callable[[Task], dict[str, Any]]


def is_esxi(server_id: str) -> bool:
    return server_id.startswith(EsxiServers.ID_PREFIX)


def from_server(
    ctx: Context, request: Request, server_id: str, vmid: int, accepted_key: str | None
) -> copies.Source:
    if is_esxi(server_id):
        esxi: EsxiServers = request.app.state.esxi_servers
        return esxi_transfer.source(esxi.client(server_id), ctx.backend, vmid)
    pve: Servers = request.app.state.pve_servers
    return pve_transfer.source(pve, pve.server(server_id), ctx.backend, vmid, accepted_key)


def into_server(
    ctx: Context,
    request: Request,
    source: copies.Source,
    server_id: str,
    *,
    node: str,
    storage: str,
    bridge: str | None,
    name: str,
) -> Job:
    if is_esxi(server_id):
        esxi: EsxiServers = request.app.state.esxi_servers
        return esxi_transfer.to_server(
            source,
            esxi.client(server_id),
            ctx.config,
            storage=storage,
            network=bridge,
            name=name,
        )
    pve: Servers = request.app.state.pve_servers
    return pve_transfer.to_server(
        source,
        pve.client(server_id),
        ctx.config,
        node=node,
        storage=storage,
        bridge=bridge,
        name=name,
    )


def start(request: Request, kind: str, job: Job) -> TaskInfo:
    registry: TaskRegistry = request.app.state.tasks
    return task_info(registry.start(kind, job))
