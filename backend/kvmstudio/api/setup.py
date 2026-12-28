from __future__ import annotations

import os
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from ..backend import BackendError
from ..backend.types import (
    BridgeProblem,
    Check,
    CheckId,
    CheckLevel,
    DriverName,
    EditableKind,
    GroupState,
)
from ..config import Config
from ..context import Context
from ..paths import library_root
from .clone import TaskInfo, task_info

router = APIRouter(prefix="/setup", tags=["setup"])


class HostCheck(BaseModel):
    id: CheckId
    level: CheckLevel
    detail: str


class DefaultNetwork(BaseModel):
    name: str
    kind: EditableKind | Literal["bridged"]
    subnet: str | None
    exists: bool
    # The bridged network: the card it joins, or why there is none to join.
    card: str | None = None
    problem: BridgeProblem | None = None


class SetupStatus(BaseModel):
    # True until a VM location is chosen: the window then opens the assistant.
    needed: bool
    user: str
    checks: list[HostCheck]
    libvirt_group: GroupState
    networks: list[DefaultNetwork]


class GroupResult(BaseModel):
    libvirt_group: GroupState


def _folder(config: Config) -> list[Check]:
    """Where the VMs go: a disk that was unplugged, or rights that changed."""
    place = config.storage.vm_default_location
    if place is None:
        return []  # the assistant asks for it
    root = library_root(config)
    if root is not None and root.is_dir():
        place = root
    if not place.is_dir():
        return [Check("folder", "fail", str(place))]
    usable = os.access(place, os.W_OK | os.X_OK)
    return [Check("folder", "ok" if usable else "warn", str(place))]


def _status(ctx: Context) -> SetupStatus:
    try:
        plan = [
            DefaultNetwork.model_validate(n, from_attributes=True)
            for n in ctx.backend.setup.default_networks()
        ]
    except BackendError:  # shown by the libvirt check
        plan = []
    return SetupStatus(
        needed=ctx.config.storage.vm_default_location is None,
        user=ctx.backend.setup.account(),
        checks=[
            HostCheck(id=c.id, level=c.level, detail=c.detail)
            for c in (*ctx.backend.setup.host_checks(), *_folder(ctx.config))
        ],
        libvirt_group=ctx.backend.setup.account_access(),
        networks=plan,
    )


@router.get("")
async def status(ctx: Context) -> SetupStatus:
    return await run_in_threadpool(_status, ctx)


@router.post("/libvirt-group")
async def join_libvirt_group(ctx: Context) -> GroupResult:
    """Ask the helper to add this account to the libvirt group (password asked by polkit)."""

    def run() -> GroupResult:
        return GroupResult(libvirt_group=ctx.backend.setup.grant_account_access())

    return await run_in_threadpool(run)


@router.post("/drivers/{name}", status_code=202)
async def install_driver(ctx: Context, request: Request, name: DriverName) -> TaskInfo:
    """Windows: download a free driver from its own site and open its installer."""
    work = ctx.backend.setup.install_driver(name)
    return task_info(request.app.state.tasks.start("driver", work, name))


@router.post("/networks")
async def create_networks(ctx: Context) -> list[str]:
    return await run_in_threadpool(ctx.backend.setup.create_default_networks)
