from __future__ import annotations

from functools import partial
from typing import Any, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from ..context import Context
from ..events import EventHub
from ..services.tasks import Phase, Task, TaskRegistry
from .vms import known_names

router = APIRouter(tags=["clone"])


class CloneRequest(BaseModel):
    kind: Literal["full", "linked"]
    name: str
    folder: str = ""


class TaskInfo(BaseModel):
    id: str
    kind: str
    state: Literal["running", "done", "failed", "cancelled"]
    progress: float
    step: str
    result: dict[str, Any]
    error_code: str | None
    error_detail: str | None
    # What it acts on, as a person names it.
    target: str = ""
    source: str = ""
    destination: str = ""
    # What a copy is doing, and how far this phase is.
    phase: Phase = ""
    done_bytes: int | None = None
    total_bytes: int | None = None
    # Bytes a second, and seconds left in this phase.
    speed: int | None = None
    seconds_left: int | None = None


class LinkedClones(BaseModel):
    names: list[str]


def _registry(request: Request) -> TaskRegistry:
    tasks: TaskRegistry = request.app.state.tasks
    return tasks


def task_info(task: Task) -> TaskInfo:
    return TaskInfo(
        id=task.id,
        kind=task.kind,
        state=task.state,
        progress=task.progress,
        step=task.step,
        result=task.result,
        error_code=task.error_code,
        error_detail=task.error_detail,
        target=task.target,
        source=task.source,
        destination=task.destination,
        phase=task.phase,
        done_bytes=task.done_bytes,
        total_bytes=task.total_bytes,
        speed=task.speed,
        seconds_left=task.seconds_left,
    )


@router.post("/vms/{uuid}/clone", status_code=202)
async def start_clone(ctx: Context, request: Request, uuid: str, body: CloneRequest) -> TaskInfo:
    """Checks the request, then copies in the background: follow /tasks/{id}."""
    job = await run_in_threadpool(
        partial(
            ctx.backend.creation.prepare_clone,
            ctx.config,
            uuid,
            body.kind,
            body.name,
            body.folder,
            confined=getattr(request.state, "role", "owner") != "owner",
        )
    )
    hub: EventHub = request.app.state.events

    def work(task: Task) -> dict[str, Any]:
        try:
            return job(task)
        finally:
            hub.broadcast({"type": "library.changed"})

    return task_info(_registry(request).start("clone", work, vm=uuid))


@router.get("/vms/{uuid}/linked-clones")
def linked_clones(ctx: Context, request: Request, uuid: str) -> LinkedClones:
    return LinkedClones(names=known_names(ctx, request, ctx.backend.vms.linked_clones(uuid)))


@router.get("/tasks/{task_id}")
def task(request: Request, task_id: str) -> TaskInfo:
    return task_info(_registry(request).get(task_id))


@router.post("/tasks/{task_id}/cancel")
def cancel(request: Request, task_id: str) -> TaskInfo:
    task = _registry(request).get(task_id)
    task.cancel.set()
    return task_info(task)
