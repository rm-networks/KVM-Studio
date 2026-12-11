"""What happens to running VMs when KVM Studio closes or changes mode.

VMs are run by libvirt and QEMU, not by KVM Studio: they keep running unless
the user asks to suspend them (state saved to disk, resumed at next start) or
to shut them down.
"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from ..backend.types import CloseAction
from ..context import Context

router = APIRouter(prefix="/session", tags=["session"])


class RunningVm(BaseModel):
    uuid: str
    name: str


class Failure(BaseModel):
    name: str
    code: str
    detail: str


class ActionResult(BaseModel):
    done: list[str]
    failed: list[Failure]


@router.get("/running")
async def running(ctx: Context) -> list[RunningVm]:
    found = await run_in_threadpool(ctx.backend.vms.running)
    return [RunningVm(uuid=uuid, name=name) for uuid, name in found]


@router.post("/running/{action}")
async def act(ctx: Context, action: CloseAction) -> ActionResult:
    """Suspend, shut down or power off every running VM; reports each failure."""
    outcome = await run_in_threadpool(ctx.backend.vms.stop_running, action)
    result = ActionResult(done=[], failed=[])
    for name, error in outcome:
        if error is None:
            result.done.append(name)
        else:
            result.failed.append(Failure(name=name, code=error.code, detail=error.detail))
    return result
