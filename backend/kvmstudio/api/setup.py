from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from ..backend import BackendError
from ..backend.types import BridgeProblem, CheckId, CheckLevel, EditableKind, GroupState
from ..context import Context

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
            for c in ctx.backend.setup.host_checks()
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


@router.post("/networks")
async def create_networks(ctx: Context) -> list[str]:
    return await run_in_threadpool(ctx.backend.setup.create_default_networks)
