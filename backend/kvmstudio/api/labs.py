"""Library folders started and stopped as labs (F-121); owner only."""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Body, Query, Request, Response
from pydantic import BaseModel, Field, SecretStr

from ..backend.types import DomainState
from ..context import Context
from ..events import EventHub
from ..services import (
    activity,
    answers,
    lab_catalogue,
    lab_check,
    lab_import,
    lab_map,
    labs,
)
from ..services import lab_file as files
from ..services.lab_catalogue import Catalogue
from ..services.lab_file import LabFile
from ..services.library import check_folder
from ..services.net_check import Status
from ..services.tasks import Task, TaskRegistry
from .clone import TaskInfo, task_info
from .networks import Network, Reservation, network_model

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


# The designer


class MapNic(BaseModel):
    mac: str
    network: str | None
    model: str
    connected: bool
    vlans: list[int]
    address: str
    reserved: str


class MapVm(BaseModel):
    uuid: str
    name: str
    state: DomainState
    folder: str
    memory_mib: int
    vcpus: int
    nics: list[MapNic]


class Place(BaseModel):
    x: int = Field(ge=0, le=lab_map.MAX_AT)
    y: int = Field(ge=0, le=lab_map.MAX_AT)


class LabMap(BaseModel):
    networks: list[Network]
    vms: list[MapVm]
    reservations: dict[str, list[Reservation]]
    # "n:<network>" or "v:<uuid>" -> where its box is.
    places: dict[str, Place]


class LabLayout(BaseModel):
    places: dict[str, Place] = Field(max_length=lab_map.MAX_BOXES)


class LabFinding(BaseModel):
    status: Status
    code: str
    about: str
    detail: str


@router.get("/map")
def lab_picture(ctx: Context, folder: str = "") -> LabMap:
    """Every network, and the VMs of the folder with their cards."""
    found = lab_map.read(ctx.backend, ctx.config, check_folder(folder))
    return LabMap(
        networks=[network_model(n) for n in found.networks],
        vms=[MapVm.model_validate(v, from_attributes=True) for v in found.vms],
        reservations={
            name: [Reservation.model_validate(r, from_attributes=True) for r in rows]
            for name, rows in found.reservations.items()
        },
        places={box: Place(x=x, y=y) for box, (x, y) in lab_map.layout().items()},
    )


@router.put("/layout", status_code=204)
def set_layout(ctx: Context, body: LabLayout) -> Response:
    """Where the boxes were put; it changes nothing else."""
    known = {f"n:{n.name}" for n in ctx.backend.networks.all()}
    known |= {f"v:{v.uuid}" for v in ctx.backend.vms.summaries()}
    lab_map.move({box: (at.x, at.y) for box, at in body.places.items()}, known)
    return Response(status_code=204)


@router.get("/check")
def check(ctx: Context, folder: str = "") -> list[LabFinding]:
    """Whether the settings of the networks and of the cards go together."""
    found = lab_check.check(lab_map.read(ctx.backend, ctx.config, check_folder(folder)))
    return [LabFinding.model_validate(f, from_attributes=True) for f in found]


# As a file, and from one


@router.get("/file")
def export(
    ctx: Context, title: Annotated[str, Query(min_length=1, max_length=200)], folder: str = ""
) -> LabFile:
    """The lab of the folder: what to build it again elsewhere, without its disks."""
    return files.export(ctx.backend, ctx.config, check_folder(folder), title)


class PlannedNetwork(BaseModel):
    name: str
    action: lab_import.Action
    here: str
    detail: str


class PlannedVm(BaseModel):
    name: str
    here: str


class LabPlan(BaseModel):
    lab: LabFile
    networks: list[PlannedNetwork]
    vms: list[PlannedVm]


def _plan(ctx: Context, lab: LabFile) -> LabPlan:
    found = lab_import.plan(ctx.backend, lab)
    return LabPlan(
        lab=lab,
        networks=[PlannedNetwork.model_validate(n, from_attributes=True) for n in found.networks],
        vms=[PlannedVm.model_validate(v, from_attributes=True) for v in found.vms],
    )


@router.post("/plan")
def plan(ctx: Context, body: Annotated[dict[str, Any], Body()]) -> LabPlan:
    """Reads a lab file and says what it would make here; makes nothing."""
    return _plan(ctx, lab_catalogue.parse(json.dumps(body).encode()))


@router.get("/catalogue")
def catalogue() -> Catalogue:
    """The labs shared by the community."""
    return lab_catalogue.catalogue()


@router.get("/catalogue/{lab_id}")
def shared(ctx: Context, lab_id: str) -> LabPlan:
    return _plan(ctx, lab_catalogue.lab(lab_id))


class LabAccount(BaseModel):
    user: str = Field(max_length=32)
    password: SecretStr = Field(max_length=127)
    region: str


class LabImport(BaseModel):
    lab: LabFile
    folder: str = ""
    # Network of the lab -> one of this computer, instead of a new one.
    networks: dict[str, str] = {}
    # VM of the lab -> its installation image.
    images: dict[str, str] = {}
    # VMs whose system installs itself, with the account below.
    unattended: list[str] = Field(default=[], max_length=100)
    account: LabAccount | None = None
    scripts: bool = True


@router.post("/import", status_code=202)
def build(ctx: Context, request: Request, body: LabImport) -> TaskInfo:
    """Makes the networks and the VMs of the lab: follow /tasks/{id}."""
    activity.about(body.lab.title)
    account = body.account

    def given(name: str) -> answers.Answers:
        if account is None:
            raise ValueError("no account")
        return answers.Answers(
            user=account.user,
            password=account.password.get_secret_value(),
            computer=answers.computer_name(name),
            region=account.region,
            time_zone=answers.host_time_zone(),
        )

    wanted = lab_import.Choices(
        folder=check_folder(body.folder),
        networks=body.networks,
        images=body.images,
        unattended=frozenset(body.unattended),
        answers=given if account else None,
        scripts=body.scripts,
    )
    job = lab_import.prepare(ctx.backend, ctx.config, request.app.state.scripts, body.lab, wanted)
    hub: EventHub = request.app.state.events

    def work(task: Task) -> dict[str, Any]:
        try:
            return job(task)
        finally:
            # Made, or taken away again: the library is read once more.
            hub.broadcast({"type": "library.changed"})

    registry: TaskRegistry = request.app.state.tasks
    return task_info(registry.start("lab_import", work, body.lab.title))
