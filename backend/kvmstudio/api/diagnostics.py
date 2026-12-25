"""Help > Diagnostics (F-131): the owner's, since it names the whole computer."""

from __future__ import annotations

import functools

from fastapi import APIRouter, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from ..context import Context
from ..services import bluescreen, diagnostics
from ..services.tasks import Task
from .clone import TaskInfo, task_info
from .guest import guest_agent

router = APIRouter(tags=["diagnostics"])


class DiagnosticFinding(BaseModel):
    part: diagnostics.Part
    status: diagnostics.Status
    code: str
    about: str
    detail: str


class Diagnostics(BaseModel):
    findings: list[DiagnosticFinding]
    # The report to join to a bug report, without names nor addresses.
    report: str


class BlueScreen(BaseModel):
    time: str
    code: str
    parameters: str
    dump: str


def _run(ctx: Context, request: Request, *, deep: bool) -> Diagnostics:
    agent = functools.partial(guest_agent, ctx)
    found = diagnostics.diagnose(
        ctx.backend, ctx.config, agent, request.app.state.plugins.problems, deep=deep
    )
    known = diagnostics.facts(ctx.backend, ctx.config, ctx.mode)
    return Diagnostics(
        findings=[DiagnosticFinding.model_validate(f, from_attributes=True) for f in found],
        report=diagnostics.report(ctx.backend, found, known),
    )


@router.get("/diagnostics")
def diagnose(ctx: Context, request: Request) -> Diagnostics:
    """Looks at this computer, its storage, its networks and its VMs; changes nothing."""
    return _run(ctx, request, deep=False)


@router.post("/diagnostics/disks", status_code=202)
def check_disks(ctx: Context, request: Request) -> TaskInfo:
    """The same, and every disk of the VMs that are off read to its end."""

    def work(_task: Task) -> dict[str, object]:
        return _run(ctx, request, deep=True).model_dump()

    return task_info(request.app.state.tasks.start("diagnostics", work))


@router.get("/vms/{uuid}/blue-screens")
async def blue_screens(ctx: Context, uuid: str) -> list[BlueScreen]:
    """What the event log of a Windows guest says of its blue screens."""
    found = await run_in_threadpool(lambda: bluescreen.blue_screens(guest_agent(ctx, uuid)))
    return [BlueScreen.model_validate(s, from_attributes=True) for s in found]
