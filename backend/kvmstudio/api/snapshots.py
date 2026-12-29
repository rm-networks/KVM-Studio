from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ..backend import types
from ..backend.types import MAX_DESCRIPTION
from ..context import Context
from ..events import EventHub
from ..services import auto_snapshots, scheduled
from ..services.auto_snapshots import Schedule
from ..services.follow import noted, read_note
from ..services.tasks import Task, TaskRegistry
from ..services.templates import refuse_template
from .clone import TaskInfo, task_info

router = APIRouter(prefix="/vms", tags=["snapshots"])


class Snapshot(BaseModel):
    name: str
    description: str
    created: int
    state: str
    parent: str | None
    current: bool
    label: str
    size: int | None
    # Copied from elsewhere without the memory it had: the VM starts when it is gone back to.
    memory_left: bool = False


class SnapshotCreate(BaseModel):
    name: str
    description: str = ""
    # Ignored for a powered-off VM; a running one is only snapshotted with it.
    memory: bool = True


class SnapshotLimits(BaseModel):
    running: bool
    raw_disks: list[str]
    raw_nvram: bool
    tpm: bool
    free: int
    memory: int


class SnapshotText(BaseModel):
    # The name shown; "" goes back to its own name.
    label: str = Field(max_length=100)
    description: str = Field(max_length=MAX_DESCRIPTION)


class LostSnapshot(BaseModel):
    name: str
    created: int
    size: int


class AutoSnapshotsChoice(BaseModel):
    # None: no automatic snapshot.
    every: auto_snapshots.Every | None
    keep: int = Field(default=3, ge=1, le=auto_snapshots.MAX_KEPT)


_NEVER = AutoSnapshotsChoice(every=None)


@router.get("/{uuid}/snapshots")
async def list_snapshots(ctx: Context, uuid: str) -> list[Snapshot]:
    found = await run_in_threadpool(ctx.backend.snapshots.all, uuid)
    return [_shown(s) for s in found]


def _shown(found: types.Snapshot) -> Snapshot:
    text, left = read_note(found.description)
    shown = Snapshot.model_validate(found, from_attributes=True)
    return shown.model_copy(update={"description": text, "memory_left": left})


def _memory_left(ctx: Context, uuid: str, name: str) -> bool:
    found = ctx.backend.snapshots.all(uuid)
    return any(s.name == name and read_note(s.description)[1] for s in found)


@router.get("/{uuid}/snapshots/limits")
async def limits(ctx: Context, uuid: str) -> SnapshotLimits:
    found = await run_in_threadpool(ctx.backend.snapshots.limits, uuid)
    return SnapshotLimits.model_validate(found, from_attributes=True)


def _registry(request: Request) -> TaskRegistry:
    registry: TaskRegistry = request.app.state.tasks
    return registry


@router.post("/{uuid}/snapshots", status_code=202)
async def take(ctx: Context, request: Request, uuid: str, body: SnapshotCreate) -> TaskInfo:
    """Checks the request, then snapshots in the background: follow /tasks/{id}."""
    await run_in_threadpool(refuse_template, ctx.backend, uuid)
    name = await run_in_threadpool(
        ctx.backend.snapshots.check_new, uuid, body.name, body.description, body.memory
    )
    hub: EventHub = request.app.state.events

    def work(task: Task) -> dict[str, Any]:
        # Known while it runs: the interface tells which VM is busy.
        task.result = {"vm": uuid}
        try:
            return {**ctx.backend.snapshots.take(uuid, name, body.description, task), "vm": uuid}
        finally:
            hub.broadcast({"type": "snapshots.changed", "uuid": uuid})

    return task_info(_registry(request).start("snapshot", work, vm=uuid))


@router.post("/{uuid}/snapshots/{name}/revert", status_code=204)
async def revert(ctx: Context, request: Request, uuid: str, name: str) -> Response:
    _registry(request).check_free([uuid])

    def back() -> None:
        left = _memory_left(ctx, uuid, name)
        ctx.backend.snapshots.revert(uuid, name)
        if left:  # it was running then
            ctx.backend.vms.power(uuid, "start")

    await run_in_threadpool(back)
    return Response(status_code=204)


@router.delete("/{uuid}/snapshots/{name}", status_code=204)
async def delete(ctx: Context, request: Request, uuid: str, name: str) -> Response:
    _registry(request).check_free([uuid])
    await run_in_threadpool(ctx.backend.snapshots.delete, uuid, name)
    return Response(status_code=204)


def _changed(request: Request, uuid: str) -> Response:
    hub: EventHub = request.app.state.events
    hub.broadcast({"type": "snapshots.changed", "uuid": uuid})
    return Response(status_code=204)


@router.patch("/{uuid}/snapshots/{name}", status_code=204)
async def describe(
    ctx: Context, request: Request, uuid: str, name: str, body: SnapshotText
) -> Response:
    """Another shown name, another description."""
    label = " ".join(body.label.split())

    def change() -> None:
        text = noted(body.description, _memory_left(ctx, uuid, name))
        ctx.backend.snapshots.describe(uuid, name, "" if label == name else label, text)

    await run_in_threadpool(change)
    return _changed(request, uuid)


@router.get("/{uuid}/lost-snapshots")
async def lost(ctx: Context, uuid: str) -> list[LostSnapshot]:
    """Those the disks hold and the VM does not know."""
    found = await run_in_threadpool(ctx.backend.snapshots.lost, uuid)
    return [LostSnapshot.model_validate(s, from_attributes=True) for s in found]


@router.delete("/{uuid}/lost-snapshots", status_code=204)
async def delete_lost(ctx: Context, request: Request, uuid: str, name: str) -> Response:
    _registry(request).check_free([uuid])
    await run_in_threadpool(ctx.backend.snapshots.delete_lost, uuid, name)
    return Response(status_code=204)


@router.get("/{uuid}/auto-snapshots")
async def automatic(ctx: Context, uuid: str) -> AutoSnapshotsChoice:
    record = await run_in_threadpool(ctx.backend.vms.record, uuid)
    found = auto_snapshots.schedule_of(record.metadata)
    return AutoSnapshotsChoice(every=found.every, keep=found.keep) if found else _NEVER


@router.put("/{uuid}/auto-snapshots", status_code=204)
async def set_automatic(ctx: Context, uuid: str, body: AutoSnapshotsChoice) -> Response:
    schedule = Schedule(body.every, body.keep) if body.every else None
    await run_in_threadpool(auto_snapshots.set_schedule, ctx.backend, uuid, schedule)
    await run_in_threadpool(scheduled.arrange, ctx.backend)
    return Response(status_code=204)
