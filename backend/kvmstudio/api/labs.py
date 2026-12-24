"""Library folders started and stopped as labs (F-121); owner only."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from ..backend.types import DomainState
from ..context import Context
from ..services import activity, labs
from ..services.library import check_folder
from ..services.tasks import TaskRegistry
from .clone import TaskInfo, task_info

router = APIRouter(prefix="/labs", tags=["labs"])


class LabPlace(BaseModel):
    uuid: str
    # None: after every rank.
    rank: int | None = Field(default=None, ge=1, le=labs.MAX_RANK)
    # Seconds before the next rank starts.
    pause: int = Field(default=0, ge=0, le=labs.MAX_PAUSE)


class LabVm(LabPlace):
    name: str
    folder: str
    state: DomainState


class LabPlaces(BaseModel):
    vms: list[LabPlace] = Field(max_length=1000)


class LabFolder(BaseModel):
    # Its path in the library; "" for the whole library.
    folder: str = ""


@router.get("")
def show(ctx: Context, folder: str = "") -> list[LabVm]:
    """The VMs of the folder, in the order they start."""
    return [
        LabVm(
            uuid=v.vm.uuid,
            name=v.vm.name,
            folder=v.vm.folder,
            state=v.vm.state,
            rank=v.place.rank,
            pause=v.place.pause,
        )
        for v in labs.lab(ctx.backend, ctx.config, check_folder(folder))
    ]


@router.put("/places", status_code=204)
def set_places(ctx: Context, body: LabPlaces) -> Response:
    labs.set_places(ctx.backend, {v.uuid: labs.Place(v.rank, v.pause) for v in body.vms})
    return Response(status_code=204)


@router.post("/start", status_code=202)
def start(ctx: Context, request: Request, body: LabFolder) -> TaskInfo:
    """Start its VMs, rank after rank: follow /tasks/{id}."""
    activity.about(body.folder)
    registry: TaskRegistry = request.app.state.tasks
    folder = check_folder(body.folder)
    return task_info(registry.start("lab", labs.prepare_start(ctx.backend, ctx.config, folder)))


@router.post("/stop", status_code=202)
def stop(ctx: Context, request: Request, body: LabFolder) -> TaskInfo:
    """Shut its VMs down in the opposite order: follow /tasks/{id}."""
    activity.about(body.folder)
    registry: TaskRegistry = request.app.state.tasks
    folder = check_folder(body.folder)
    return task_info(registry.start("lab", labs.prepare_stop(ctx.backend, ctx.config, folder)))
