"""Backups of the VMs of this computer (F-122); owner only."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from ..context import Context
from ..services import backups, scheduled
from ..services.tasks import TaskRegistry
from .clone import TaskInfo, task_info

router = APIRouter(prefix="/vms/{uuid}/backups", tags=["backups"])


class BackupSettings(BaseModel):
    # "": no backup is wanted.
    folder: str = Field(default="", max_length=4096)
    every: backups.Every | None = None
    keep: int = Field(default=5, ge=1, le=backups.MAX_KEPT)


class BackupFile(BaseModel):
    file: str
    created: float
    size: int
    scheduled: bool
    missing: list[str]


class VmBackups(BaseModel):
    settings: BackupSettings
    backups: list[BackupFile]
    # Bytes left in the folder; None when it is not there, or not chosen.
    free: int | None


class WhichBackup(BaseModel):
    file: str = Field(max_length=4096)


@router.get("")
def show(ctx: Context, uuid: str) -> VmBackups:
    chosen = backups.settings_of(ctx.backend.vms.record(uuid).metadata)
    found = backups.backups(chosen.folder, uuid)
    return VmBackups(
        settings=BackupSettings(folder=chosen.folder, every=chosen.every, keep=chosen.keep),
        backups=[BackupFile.model_validate(b, from_attributes=True) for b in found],
        free=backups.free_space(chosen.folder),
    )


@router.put("", status_code=204)
def choose(ctx: Context, uuid: str, body: BackupSettings) -> Response:
    chosen = backups.Settings(body.folder, body.every, body.keep)
    backups.set_settings(ctx.backend, ctx.config, uuid, chosen)
    scheduled.arrange(ctx.backend)
    return Response(status_code=204)


@router.post("", status_code=202)
def make(ctx: Context, request: Request, uuid: str) -> TaskInfo:
    """Back the VM up now: follow /tasks/{id}."""
    registry: TaskRegistry = request.app.state.tasks
    job = backups.prepare(ctx.backend, ctx.config, uuid)
    return task_info(registry.start(backups.KIND, job, vm=uuid))


@router.post("/check", status_code=202)
def check(ctx: Context, request: Request, uuid: str, body: WhichBackup) -> TaskInfo:
    """Compare a backup with its digests: follow /tasks/{id}."""
    job = backups.prepare_check(ctx.backend, uuid, body.file)
    registry: TaskRegistry = request.app.state.tasks
    return task_info(registry.start("backup_check", job))


@router.delete("", status_code=204)
def delete(ctx: Context, uuid: str, file: str) -> Response:
    backups.delete(ctx.backend, uuid, file)
    return Response(status_code=204)
