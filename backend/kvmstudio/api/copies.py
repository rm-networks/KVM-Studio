"""Where a copy comes from and where it goes, by the identifiers of the interface."""

from __future__ import annotations

import contextlib
import threading
import time
from collections.abc import Callable
from dataclasses import asdict
from functools import partial
from typing import Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel

from ..context import Context
from ..errors import ApiException
from ..esxi import transfer as esxi_transfer
from ..esxi.servers import EsxiServers
from ..pve import transfer as pve_transfer
from ..pve.servers import MANAGED_PREFIX, Servers
from ..services import activity, copies, unfinished
from ..services.tasks import Task, TaskRegistry
from ..services.unfinished import Asked, Leftovers
from .clone import TaskInfo, task_info

router = APIRouter(prefix="/copies", tags=["copies"])

Job = Callable[[Task], dict[str, Any]]


class How(BaseModel):
    """live: a VM that runs goes on until the last changes, then starts there."""

    live: bool = False
    snapshots: bool = False


def is_esxi(server_id: str) -> bool:
    return server_id.startswith(EsxiServers.ID_PREFIX)


def from_server(
    ctx: Context,
    request: Request,
    server_id: str,
    vmid: int,
    accepted_key: str | None,
    how: How,
) -> copies.Source:
    if is_esxi(server_id):
        esxi: EsxiServers = request.app.state.esxi_servers
        return esxi_transfer.source(
            esxi.client(server_id), ctx.backend, vmid, live=how.live, snapshots=how.snapshots
        )
    if server_id.startswith(MANAGED_PREFIX):  # its disks go over SSH
        raise ApiException(409, "pdm.not_offered", server_id)
    pve: Servers = request.app.state.pve_servers
    return pve_transfer.source(
        pve,
        pve.server(server_id),
        ctx.backend,
        vmid,
        accepted_key,
        live=how.live,
        snapshots=how.snapshots,
    )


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
    accepted_key: str | None,
) -> Job:
    if is_esxi(server_id):
        esxi: EsxiServers = request.app.state.esxi_servers
        return esxi_transfer.to_server(
            source,
            esxi.client(server_id).on(node),
            ctx.config,
            storage=storage,
            network=bridge,
            name=name,
        )
    if server_id.startswith(MANAGED_PREFIX):  # its disks go over SSH
        raise ApiException(409, "pdm.not_offered", server_id)
    pve: Servers = request.app.state.pve_servers
    return pve_transfer.to_server(
        source,
        pve,
        pve.server(server_id),
        ctx.backend,
        ctx.config,
        accepted_key=accepted_key,
        node=node,
        storage=storage,
        bridge=bridge,
        name=name,
    )


def start(
    request: Request,
    kind: str,
    body: BaseModel,
    target: str,
    build: Callable[[Leftovers | None], Job],
    vm: str = "",
) -> TaskInfo:
    """Start a copy that can go on once cut: build is given the one it takes up, if any.

    vm: the VM of this computer that is copied.
    """
    registry: TaskRegistry = request.app.state.tasks
    asked = Asked(kind, request.url.path, body.model_dump(mode="json"), target, time.time())
    cut, operation = None, request.query_params.get("resume")
    if operation is not None:
        cut = unfinished.take_up(operation)
        if cut is None or cut.asked is None:
            raise ApiException(404, "copy.not_found", "This copy is over, or running")
        if not _same(cut.asked, asked):
            cut.leave()
            raise ApiException(409, "copy.not_found", "This copy was another one")
    try:
        job = build(cut)
        task = registry.start(kind, job, target, asked=asked, cut=cut, vm=vm)
    except BaseException:
        if cut is not None:
            cut.leave()
        raise
    return task_info(task)


def _same(before: Asked, now: Asked) -> bool:
    """The key of a server may have been accepted since, and a file be replaced."""

    def what(asked: Asked) -> object:
        body = {k: v for k, v in asked.body.items() if k not in ("accepted_key", "replace")}
        return asked.path, body

    return what(before) == what(now)


class CutCopy(BaseModel):
    """A copy that was cut, and the request that takes it up with ?resume=<id>."""

    id: str
    kind: str
    path: str
    body: dict[str, Any]
    target: str
    since: float


@router.get("/unfinished")
def cut_copies() -> list[CutCopy]:
    return [CutCopy(id=cut.id, **asdict(cut.asked)) for cut in unfinished.can_go_on() if cut.asked]


@router.delete("/unfinished/{operation}", status_code=204)
def give_up(request: Request, operation: str) -> Response:
    """Forget a copy that was cut, with what it had made."""
    cut = unfinished.take_up(operation)
    if cut is None:
        raise ApiException(404, "copy.not_found", "This copy is over, or running")
    cut.start_over()
    # What waits on a server goes now if it is connected, or when it is.
    cut.close()
    for servers, clean in (
        (request.app.state.pve_servers, pve_transfer.clean),
        (request.app.state.esxi_servers, esxi_transfer.clean),
    ):
        for server in servers.all():
            with contextlib.suppress(ApiException):
                clean_later(request, server.host, partial(clean, servers.client(server.id)))
    return Response(status_code=204)


def clean_later(request: Request, host: str, clean: Callable[[], list[str]]) -> None:
    """Remove what copies cut last time left there; the person does not wait for it."""
    log: activity.Activity = request.app.state.activity

    def work() -> None:
        with contextlib.suppress(ApiException, OSError):
            for left in clean():
                log.add(activity.Entry(time.time(), "cleanup", "auto", f"{host}, {left}"))

    threading.Thread(target=work, name="server-cleanup", daemon=True).start()
