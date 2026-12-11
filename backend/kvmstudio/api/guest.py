from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from ..backend.types import WINDOWS_INSTALLER, GuestFamily, VirtioState
from ..context import Context

router = APIRouter(prefix="/vms", tags=["guest"])


class GuestToolsInfo(BaseModel):
    active: bool
    family: GuestFamily | None
    agent: bool
    # The tools CD is in a drive (put back the previous media with eject).
    inserted: bool
    # The virtio-win ISO of the Preferences, as configured, and what is wrong with it.
    virtio_win: str | None
    virtio_state: VirtioState
    linux_command: str


class InsertRequest(BaseModel):
    family: GuestFamily


class InsertResult(BaseModel):
    drive: str
    # The drive or the agent channel is only in the config yet: power the VM
    # off and start it again (a reboot inside the guest is not enough).
    restart_required: bool
    # Windows: virtio-win-guest-tools.exe is on the CD.
    installer: str | None


class EjectResult(BaseModel):
    drives: list[str]


class AgentStatus(BaseModel):
    responding: bool


@router.get("/{uuid}/guest-tools")
async def info(ctx: Context, uuid: str) -> GuestToolsInfo:
    state = await run_in_threadpool(ctx.backend.guest_tools.state, ctx.config, uuid)
    return GuestToolsInfo(
        active=state.active,
        family=state.family,
        agent=state.agent,
        inserted=state.inserted,
        virtio_win=state.virtio_win,
        virtio_state=state.virtio_state,
        linux_command=state.linux_command,
    )


@router.post("/{uuid}/guest-tools")
async def insert(ctx: Context, uuid: str, body: InsertRequest) -> InsertResult:
    drive, restart = await run_in_threadpool(
        ctx.backend.guest_tools.insert, ctx.config, uuid, body.family
    )
    installer = WINDOWS_INSTALLER if body.family == "windows" else None
    return InsertResult(drive=drive, restart_required=restart, installer=installer)


@router.post("/{uuid}/guest-tools/eject")
async def eject(ctx: Context, uuid: str) -> EjectResult:
    return EjectResult(drives=await run_in_threadpool(ctx.backend.guest_tools.eject, uuid))


@router.get("/{uuid}/agent")
async def agent(ctx: Context, uuid: str) -> AgentStatus:
    responding = await run_in_threadpool(ctx.backend.guest_tools.agent_responds, uuid)
    return AgentStatus(responding=responding)
