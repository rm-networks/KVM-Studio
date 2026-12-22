"""Export of a VM to an OVA file on the host (F-86); owner only."""

from __future__ import annotations

import os

from fastapi import APIRouter, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from ..context import Context
from ..errors import ApiException
from ..paths import in_iso_library, resolve
from ..services.tasks import TaskRegistry
from .clone import TaskInfo, task_info
from .vms import VmName

router = APIRouter(prefix="/vms", tags=["export"])


class ExportRequest(BaseModel):
    folder: str
    # Without its extension.
    name: VmName


@router.post("/{uuid}/export", status_code=202)
async def export(ctx: Context, request: Request, uuid: str, body: ExportRequest) -> TaskInfo:
    """Checks the request, then writes the file in the background: follow /tasks/{id}."""
    if not os.path.isabs(body.folder):
        raise ApiException(422, "files.not_absolute", f"{body.folder} is not an absolute path")
    folder = resolve(body.folder)
    if not folder.is_dir():
        raise ApiException(404, "files.no_folder", f"{folder} is not a folder")
    dest = folder / f"{body.name}.ova"
    if in_iso_library(dest, ctx.config):
        raise ApiException(403, "export.iso_library", "ISO libraries are read only")
    if dest.exists():
        raise ApiException(409, "export.exists", f"{dest} already exists")
    if not os.access(folder, os.W_OK | os.X_OK):
        raise ApiException(403, "export.unwritable", f"Cannot write in {folder}")
    job = await run_in_threadpool(ctx.backend.creation.prepare_export, uuid, dest)
    registry: TaskRegistry = request.app.state.tasks
    return task_info(registry.start("export", job))
