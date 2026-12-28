"""Backups of a Proxmox VE server (owner only)."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from ..errors import ApiException
from ..pve import backups
from ..pve import node as nodes
from ..pve import vms as remote
from ..pve.client import PveClient
from ..services import activity
from ..services.tasks import Task, TaskRegistry
from .clone import TaskInfo, task_info

router = APIRouter(prefix="/pve/servers/{server_id}", tags=["pve"])


class PveBackup(BaseModel):
    volume: str
    storage: str
    vmid: int | None
    vm: bool
    created: int
    size: int
    notes: str
    protected: bool


class PveBackupJob(BaseModel):
    id: str
    enabled: bool
    schedule: str
    next: int | None
    storage: str
    mode: str
    vmids: list[int] | None
    pool: str
    comment: str


class PveBackups(BaseModel):
    # Storages that take backups.
    storages: list[str]
    backups: list[PveBackup]
    jobs: list[PveBackupJob]


class PveBackupCreate(BaseModel):
    storage: str
    mode: backups.Mode = "snapshot"
    notes: str = Field(default="", max_length=1024)


class PveRestore(BaseModel):
    volume: str = Field(max_length=512)
    # None: where each disk was.
    storage: str | None = None
    # The VM it takes the place of; None: a new one.
    over: int | None = Field(default=None, ge=100)


class PveBackupJobCreate(BaseModel):
    schedule: str = Field(max_length=128)
    storage: str
    mode: backups.Mode = "snapshot"
    # None: every VM of the server, and those to come.
    vmids: list[int] | None = Field(default=None, min_length=1, max_length=1000)
    keep: int | None = Field(default=None, ge=1, le=1000)
    comment: str = Field(default="", max_length=512)


class PveBackupJobChange(BaseModel):
    enabled: bool


def _client(request: Request, server_id: str) -> PveClient:
    client: PveClient = request.app.state.pve_servers.client(server_id)
    return client


def _start(request: Request, kind: str, client: PveClient, upids: list[str], name: str) -> TaskInfo:
    def job(task: Task) -> dict[str, object]:
        for upid in upids:
            nodes.follow(client, upid, task, name)
        return {"name": name}

    registry: TaskRegistry = request.app.state.tasks
    return task_info(registry.start(kind, job, name))


@router.get("/nodes/{node}/backups")
def read(request: Request, server_id: str, node: str) -> PveBackups:
    client = _client(request, server_id)
    return PveBackups.model_validate(
        {
            "storages": backups.storages(client, node),
            "backups": backups.held(client, node),
            "jobs": backups.jobs(client),
        },
        from_attributes=True,
    )


@router.post("/vms/{vmid}/backup", status_code=202)
def make(request: Request, server_id: str, vmid: int, body: PveBackupCreate) -> TaskInfo:
    """Back a VM up now: follow /tasks/{id}."""
    client = _client(request, server_id)
    vm = remote.find(client, vmid)
    activity.about(vm.name)
    upid = backups.make(client, vm, body.storage, body.mode, body.notes)
    return _start(request, "pve_backup", client, [upid], vm.name)


@router.post("/nodes/{node}/restore", status_code=202)
def restore(request: Request, server_id: str, node: str, body: PveRestore) -> TaskInfo:
    """A VM from a backup: follow /tasks/{id}."""
    client = _client(request, server_id)
    activity.about(body.volume)
    vmid, upid = backups.restore(client, node, body.volume, storage=body.storage, over=body.over)
    return _start(request, "pve_restore", client, [upid], str(vmid))


@router.delete("/nodes/{node}/backups", status_code=204)
def delete(request: Request, server_id: str, node: str, volume: str) -> Response:
    activity.about(volume)
    backups.delete(_client(request, server_id), node, volume)
    return Response(status_code=204)


@router.post("/backup-jobs", status_code=204)
def create_job(request: Request, server_id: str, body: PveBackupJobCreate) -> Response:
    activity.about(body.schedule)
    backups.create_job(_client(request, server_id), backups.NewJob(**body.model_dump()))
    return Response(status_code=204)


@router.put("/backup-jobs/{job}", status_code=204)
def change_job(request: Request, server_id: str, job: str, body: PveBackupJobChange) -> Response:
    activity.about(job)
    backups.enable_job(_client(request, server_id), job, body.enabled)
    return Response(status_code=204)


@router.delete("/backup-jobs/{job}", status_code=204)
def delete_job(request: Request, server_id: str, job: str) -> Response:
    activity.about(job)
    backups.delete_job(_client(request, server_id), job)
    return Response(status_code=204)


@router.post("/backup-jobs/{job}/run", status_code=202)
def run_job(request: Request, server_id: str, job: str) -> TaskInfo:
    """Now, without waiting for its time: follow /tasks/{id}."""
    client = _client(request, server_id)
    activity.about(job)
    upids = backups.run_job(client, job)
    if not upids:
        raise ApiException(409, "pve.job_empty", job)
    return _start(request, "pve_backup", client, upids, job)
