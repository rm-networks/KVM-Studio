"""Export of a VM to files on the host (F-86); owner only."""

from __future__ import annotations

import os

from fastapi import APIRouter, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from ..backend.types import ExportFormat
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
    format: ExportFormat = "ova"


@router.post("/{uuid}/export", status_code=202)
async def export(ctx: Context, request: Request, uuid: str, body: ExportRequest) -> TaskInfo:
    """Checks the request, then writes the file in the background: follow /tasks/{id}."""
    if not os.path.isabs(body.folder):
        raise ApiException(422, "files.not_absolute", f"{body.folder} is not an absolute path")
    folder = resolve(body.folder)
    if not folder.is_dir():
        raise ApiException(404, "files.no_folder", f"{folder} is not a folder")
    # The folder of an OVF has the name alone.
    dest = folder / (body.name if body.format == "ovf" else f"{body.name}.{body.format}")
    if in_iso_library(dest, ctx.config):
        raise ApiException(403, "export.iso_library", "ISO libraries are read only")
    if not os.access(folder, os.W_OK | os.X_OK):
        raise ApiException(403, "export.unwritable", f"Cannot write in {folder}")
    job = await run_in_threadpool(ctx.backend.creation.prepare_export, uuid, dest, fmt=body.format)
    registry: TaskRegistry = request.app.state.tasks
    return task_info(registry.start("export", job, vm=uuid))
