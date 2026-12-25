from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ..auth.roles import only_vms, reaches
from ..context import Context
from ..events import EventHub
from ..paths import library_root
from ..services import folder_order, library
from ..services.tasks import TaskRegistry
from .vms import KeptFile

router = APIRouter(prefix="/library", tags=["library"])


class LibraryInfo(BaseModel):
    root: str | None
    folders: list[str]
    # Display order chosen by drag and drop: parent folder -> names.
    order: dict[str, list[str]] = {}


class FolderCreate(BaseModel):
    path: str


class FolderRename(BaseModel):
    path: str
    name: str


class FolderRef(BaseModel):
    path: str


class FolderMove(BaseModel):
    path: str
    parent: str
    # Name of the folder to come before in the new parent (None: last).
    before: str | None = None


class FolderMovePlan(BaseModel):
    folder: str
    target: str
    vms: list[str]
    running: list[str]
    blockers: list[str]


class FolderOrder(BaseModel):
    parent: str
    names: list[str] = Field(max_length=1000)


class VmDeletion(BaseModel):
    uuid: str
    name: str
    delete: list[str]
    keep: list[KeptFile]


class FolderDeletionPlan(BaseModel):
    folder: str
    vms: list[VmDeletion]
    extra_files: list[str]
    keep: list[KeptFile]
    running: list[str]


class FolderDeletionResult(BaseModel):
    failed: list[str]


def _changed(request: Request) -> None:
    hub: EventHub = request.app.state.events
    hub.broadcast({"type": "library.changed"})


async def _free(ctx: Context, request: Request, folder: str) -> None:
    """Before the files of a folder change: no task may be reading them."""
    tasks: TaskRegistry = request.app.state.tasks
    if tasks.busy():
        tasks.check_free(await run_in_threadpool(library.vms_in, ctx.backend, ctx.config, folder))


@router.get("")
async def info(ctx: Context, request: Request) -> LibraryInfo:
    def run() -> LibraryInfo:
        vms = ctx.backend.vms.files()
        places = library.placements(vms, ctx.config)
        root = library_root(ctx.config)
        folders, order = library.list_folders(ctx.config, places), folder_order.load()
        if only_vms(request) is not None:
            # The folders on the way to its VMs, and nothing of the others.
            own = [
                f"{place.folder}/"
                for vm, place in zip(vms, places, strict=True)
                if reaches(request, vm.uuid)
            ]
            folders = [f for f in folders if any(o.startswith(f"{f}/") for o in own)]
            order = {}
        return LibraryInfo(root=str(root) if root else None, folders=folders, order=order)

    return await run_in_threadpool(run)


@router.post("/folders", status_code=201)
async def create(ctx: Context, request: Request, body: FolderCreate) -> FolderRef:
    path = await run_in_threadpool(library.create_folder, ctx.config, body.path)
    _changed(request)
    return FolderRef(path=path)


@router.get("/folders/move-plan")
async def move_plan(
    ctx: Context, path: Annotated[str, Query()], parent: Annotated[str, Query()]
) -> FolderMovePlan:
    plan = await run_in_threadpool(library.plan_folder_move, ctx.backend, ctx.config, path, parent)
    return FolderMovePlan.model_validate(plan, from_attributes=True)


@router.post("/folders/open", status_code=204)
async def open_folder(ctx: Context, body: FolderRef) -> Response:
    """The folder named in the library, never a path sent as such (owner only)."""
    await run_in_threadpool(library.open_folder, ctx.config, body.path)
    return Response(status_code=204)


@router.post("/folders/move")
async def move(ctx: Context, request: Request, body: FolderMove) -> FolderRef:
    await _free(ctx, request, body.path)
    path = await run_in_threadpool(
        library.move_folder, ctx.backend, ctx.config, body.path, body.parent, body.before
    )
    _changed(request)
    return FolderRef(path=path)


@router.put("/order", status_code=204)
async def set_order(ctx: Context, request: Request, body: FolderOrder) -> Response:
    parent = library.check_folder(body.parent)
    names = [n for n in body.names if library.check_folder(n) == n and "/" not in n]
    await run_in_threadpool(folder_order.set_order, parent, names)
    _changed(request)
    return Response(status_code=204)


@router.post("/folders/rename")
async def rename(ctx: Context, request: Request, body: FolderRename) -> FolderRef:
    await _free(ctx, request, body.path)
    path = await run_in_threadpool(
        library.rename_folder, ctx.backend, ctx.config, body.path, body.name
    )
    _changed(request)
    return FolderRef(path=path)


@router.get("/folders/deletion-plan")
async def deletion_plan(ctx: Context, path: Annotated[str, Query()]) -> FolderDeletionPlan:
    plan = await run_in_threadpool(library.plan_folder_deletion, ctx.backend, ctx.config, path)
    return FolderDeletionPlan(
        folder=plan.folder,
        vms=[
            VmDeletion(
                uuid=v.uuid,
                name=v.name,
                delete=v.delete,
                keep=[KeptFile(path=k.path, reason=k.reason) for k in v.keep],
            )
            for v in plan.vms
        ],
        extra_files=plan.extra_files,
        keep=[KeptFile(path=k.path, reason=k.reason) for k in plan.keep],
        running=plan.running,
    )


@router.delete("/folders")
async def delete(
    ctx: Context, request: Request, path: Annotated[str, Query()]
) -> FolderDeletionResult:
    await _free(ctx, request, path)
    failed = await run_in_threadpool(library.delete_folder, ctx.backend, ctx.config, path)
    _changed(request)
    return FolderDeletionResult(failed=failed)
