from __future__ import annotations

import contextlib
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response
from pydantic import AfterValidator, BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ..auth.roles import only_vms, reaches
from ..backend.types import DomainState, KeepReason, PowerAction
from ..context import Context
from ..errors import ApiException
from ..events import EventHub
from ..names import is_file_name
from ..paths import is_strictly_within, library_root
from ..services import deletion, library, templates, vm_view
from ..services.library import Drift, Files
from ..services.tasks import TaskRegistry

router = APIRouter(prefix="/vms", tags=["vms"])


# Names end up as folder names: no slash, no control characters, no leading dot.


def _check_name(name: str) -> str:
    if not is_file_name(name):
        raise ValueError("invalid virtual machine name")
    return name


VmName = Annotated[str, AfterValidator(_check_name)]


def _check_display_name(name: str) -> str:
    name = name.strip()
    if not name.isprintable():
        raise ValueError("invalid name")
    return name


# Only shown, never a file: anything one line can hold.
DisplayName = Annotated[str, Field(max_length=64), AfterValidator(_check_display_name)]


class VmSummary(BaseModel):
    uuid: str
    name: str
    state: DomainState
    vcpus: int
    memory_mib: int
    persistent: bool
    folder: str
    managed: bool
    drift: list[Drift]
    files: Files
    notes: str
    template: bool
    # The kind of the task that works on it ("clone", "backup"...), empty without one.
    lock: str = ""


class MoveRequest(BaseModel):
    folder: str


class ImportResult(BaseModel):
    copied: list[str]
    originals: list[str]


class TemplateState(BaseModel):
    template: bool


class VmUpdate(BaseModel):
    name: VmName


class KeptFile(BaseModel):
    path: str
    reason: KeepReason


class DeletionPlan(BaseModel):
    delete: list[str]
    keep: list[KeptFile]


class DeletionResult(BaseModel):
    deleted: list[str]
    failed: list[str]
    keep: list[KeptFile]


def known_names(ctx: Context, request: Request, names: list[str]) -> list[str]:
    """These VMs, without the name of those the caller was not given."""
    if only_vms(request) is None:
        return names
    seen = {vm.name for vm in ctx.backend.vms.summaries() if reaches(request, vm.uuid)}
    return [name if name in seen else "?" for name in names]


@router.get("")
def list_vms(ctx: Context, request: Request) -> list[VmSummary]:
    tasks: TaskRegistry = request.app.state.tasks
    busy = tasks.busy()
    return [
        VmSummary(**e.as_dict(), lock=busy.get(e.uuid, ""))
        for e in vm_view.all_vms(ctx.backend, ctx.config)
        if reaches(request, e.uuid)
    ]


@router.post("/{uuid}/power/{action}", status_code=204)
def power(
    ctx: Context,
    request: Request,
    uuid: str,
    action: PowerAction,
    force: Annotated[bool, Query()] = False,
) -> Response:
    """force: start a VM even though linked clones depend on its disks."""
    if action == "start":
        templates.refuse_template(ctx.backend, uuid)
    if only_vms(request) is not None:
        force = False  # these clones may be the VMs of others
    if action == "start" and not force and (clones := ctx.backend.vms.linked_clones(uuid)):
        raise ApiException(
            409,
            "vm.has_linked_clones",
            "Linked clones depend on it: " + ", ".join(known_names(ctx, request, clones)),
        )

    ctx.backend.vms.power(uuid, action)
    return Response(status_code=204)


@router.patch("/{uuid}", status_code=204)
def update(ctx: Context, uuid: str, body: VmUpdate) -> Response:
    ctx.backend.vms.rename(uuid, body.name)
    return Response(status_code=204)


@router.put("/{uuid}/template", status_code=204)
async def set_template(ctx: Context, request: Request, uuid: str, body: TemplateState) -> Response:
    """Make a powered off VM a template, or a template a VM again."""
    await run_in_threadpool(templates.convert, ctx.backend, uuid, body.template)
    _library_changed(request)
    return Response(status_code=204)


@router.get("/{uuid}/deletion-plan")
async def deletion_plan(ctx: Context, uuid: str) -> DeletionPlan:
    plan = await run_in_threadpool(deletion.plan_deletion, ctx.backend, uuid, ctx.config)
    return DeletionPlan(
        delete=plan.delete, keep=[KeptFile(path=k.path, reason=k.reason) for k in plan.keep]
    )


def _tasks(request: Request) -> TaskRegistry:
    tasks: TaskRegistry = request.app.state.tasks
    return tasks


def _library_changed(request: Request) -> None:
    hub: EventHub = request.app.state.events
    hub.broadcast({"type": "library.changed"})


@router.delete("/{uuid}")
async def delete(
    ctx: Context, request: Request, uuid: str, files: Annotated[bool, Query()] = False
) -> DeletionResult:
    _tasks(request).check_free([uuid])

    def run() -> tuple[deletion.DeletionPlan, deletion.DeletionReport]:
        place = library.placement_of(ctx.backend, ctx.config, uuid)
        result = deletion.delete_vm(ctx.backend, uuid, ctx.config, delete_files=files)
        root = library_root(ctx.config)
        # The VM's own folder goes too once it is empty (never a library folder).
        vm_dir = place.vm_dir
        if files and place.managed and vm_dir and root and is_strictly_within(vm_dir, root):
            with contextlib.suppress(OSError):
                vm_dir.rmdir()
        return result

    plan, report = await run_in_threadpool(run)
    _library_changed(request)
    return DeletionResult(
        deleted=report.deleted,
        failed=report.failed,
        keep=[KeptFile(path=k.path, reason=k.reason) for k in plan.keep],
    )


@router.post("/{uuid}/move", status_code=204)
async def move(ctx: Context, request: Request, uuid: str, body: MoveRequest) -> Response:
    _tasks(request).check_free([uuid])
    await run_in_threadpool(library.move_vm, ctx.backend, ctx.config, uuid, body.folder)
    _library_changed(request)
    return Response(status_code=204)


class TidyPlan(BaseModel):
    vm_dir: str
    moves: list[tuple[str, str]]


@router.get("/{uuid}/tidy")
async def tidy_plan(ctx: Context, uuid: str) -> TidyPlan:
    plan = await run_in_threadpool(library.plan_tidy, ctx.backend, ctx.config, uuid)
    return TidyPlan(vm_dir=plan.vm_dir, moves=plan.moves)


@router.post("/{uuid}/tidy")
async def tidy(ctx: Context, request: Request, uuid: str) -> TidyPlan:
    _tasks(request).check_free([uuid])
    plan = await run_in_threadpool(library.tidy_vm_files, ctx.backend, ctx.config, uuid)
    _library_changed(request)
    return TidyPlan(vm_dir=plan.vm_dir, moves=plan.moves)


@router.post("/{uuid}/import")
async def import_files(
    ctx: Context, request: Request, uuid: str, body: MoveRequest
) -> ImportResult:
    _tasks(request).check_free([uuid])
    result = await run_in_threadpool(
        library.import_vm_files, ctx.backend, ctx.config, uuid, body.folder
    )
    _library_changed(request)
    return ImportResult(copied=result.copied, originals=result.originals)
