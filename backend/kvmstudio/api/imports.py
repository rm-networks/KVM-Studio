"""Import of an OVA, an OVF or a disk made elsewhere (F-85); owner only."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ..backend import types as model
from ..backend.profiles import DiskBus
from ..context import Context
from ..errors import ApiException
from ..paths import resolve
from ..services import activity, importing
from ..services.tasks import Task, TaskRegistry
from .clone import TaskInfo, task_info
from .create import NicChoice
from .vms import VmName

router = APIRouter(prefix="/import", tags=["import"])


class ImportSource(BaseModel):
    path: str = Field(max_length=4096)


class ImportDisk(BaseModel):
    name: str
    size: int
    capacity: int


class ImportNic(BaseModel):
    network: str
    model: str
    # Its address in a backup; "" when it has none, or when a VM here uses it.
    mac: str


class ImportNicChoice(NicChoice):
    mac: str = Field(default="", pattern=r"^([0-9a-f][02468ace](:[0-9a-f]{2}){5})?$")


class ImportPlan(BaseModel):
    """What the file describes, for the person to keep or change."""

    name: str
    profile: str
    # The guest system as the file names it.
    system: str
    memory_mib: int
    vcpus: int
    threads: int
    uefi: bool
    secure_boot: bool
    tpm: bool
    # Kept by a backup; None for what other software made.
    disk_bus: DiskBus | None
    disks: list[ImportDisk]
    nics: list[ImportNic]
    notes: str
    # Codes the interface puts into words.
    warnings: list[str]
    # Devices with no equivalent here.
    ignored: list[str]


class ImportRequest(BaseModel):
    path: str = Field(max_length=4096)
    name: VmName
    folder: str = ""
    profile: str
    memory_mib: int = Field(ge=64, le=4 * 1024 * 1024)
    vcpus: int = Field(ge=1, le=512)
    threads: int = Field(default=1, ge=1, le=8)
    uefi: bool
    secure_boot: bool = False
    tpm: bool = False
    disk_bus: DiskBus = "sata"
    nics: list[ImportNicChoice] = []


def _path(given: str) -> Path:
    if not os.path.isabs(given):
        raise ApiException(422, "files.not_absolute", f"{given} is not an absolute path")
    return resolve(given)


@router.post("/plan")
async def plan(ctx: Context, body: ImportSource) -> ImportPlan:
    """Reads the file; nothing is made."""
    found = await run_in_threadpool(ctx.backend.storage.read_appliance, _path(body.path))
    used = await run_in_threadpool(importing.addresses, ctx.backend)
    warnings = await run_in_threadpool(importing.warnings, ctx.backend, found)
    return ImportPlan(
        name=found.name,
        profile=found.profile,
        system=found.system,
        memory_mib=found.memory_mib,
        vcpus=found.vcpus,
        threads=found.threads,
        uefi=found.uefi,
        secure_boot=found.secure_boot,
        tpm=found.tpm,
        disk_bus=found.disk_bus,
        disks=[ImportDisk(name=d.name, size=d.size, capacity=d.capacity) for d in found.disks],
        nics=[
            ImportNic(network=n.network, model=n.model, mac="" if n.mac in used else n.mac)
            for n in found.nics
        ],
        notes=found.notes,
        warnings=warnings,
        ignored=found.ignored,
    )


@router.post("", status_code=202)
async def start(ctx: Context, request: Request, body: ImportRequest) -> TaskInfo:
    """Checks the request, then makes the VM in the background: follow /tasks/{id}."""
    activity.about(body.name)
    choices = importing.ImportChoices(
        name=body.name,
        folder=body.folder,
        profile=body.profile,
        memory_mib=body.memory_mib,
        vcpus=body.vcpus,
        uefi=body.uefi,
        secure_boot=body.secure_boot,
        disk_bus=body.disk_bus,
        nics=[model.NicChoice(n.network, n.model, n.mac) for n in body.nics],
        tpm=body.tpm,
        threads=body.threads,
    )
    job = await run_in_threadpool(
        importing.prepare, ctx.backend, ctx.config, _path(body.path), choices
    )
    hub = request.app.state.events

    def work(task: Task) -> dict[str, Any]:
        try:
            return job(task)
        finally:
            hub.broadcast({"type": "library.changed"})

    registry: TaskRegistry = request.app.state.tasks
    return task_info(registry.start("import", work))
