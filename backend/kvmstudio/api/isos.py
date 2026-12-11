from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from .. import rules
from ..backend.types import IsoProblem
from ..context import Context
from ..isolib import scan
from ..paths import confine

router = APIRouter(tags=["isos"])


class IsoLibraryStatus(BaseModel):
    name: str
    path: str
    available: bool


class IsoFile(BaseModel):
    library: str
    path: str
    relative: str
    size: int
    mtime: float


class IsoListing(BaseModel):
    libraries: list[IsoLibraryStatus]
    isos: list[IsoFile]


class AccessProblem(BaseModel):
    kind: IsoProblem
    path: str


class AccessReport(BaseModel):
    path: str
    identity: str | None
    readable: bool
    problems: list[AccessProblem]
    commands: list[str]


class AccessFix(BaseModel):
    path: str


class CdromDevice(BaseModel):
    target: str
    bus: str
    path: str | None


class MediaChange(BaseModel):
    path: str | None


@router.get("/isos")
async def list_isos(ctx: Context) -> IsoListing:
    statuses, files = await run_in_threadpool(scan.scan, ctx.config)
    return IsoListing(
        libraries=[
            IsoLibraryStatus(name=s.name, path=s.path, available=s.available) for s in statuses
        ],
        isos=[
            IsoFile(library=f.library, path=f.path, relative=f.relative, size=f.size, mtime=f.mtime)
            for f in files
        ],
    )


def _report(ctx: Context, path: str) -> AccessReport:
    target = confine(path, ctx.config)
    report = ctx.backend.isos.access(str(target))
    return AccessReport(
        path=report.path,
        identity=report.identity,
        readable=report.readable,
        problems=[AccessProblem(kind=k, path=p) for k, p in report.problems],
        commands=report.commands,
    )


@router.get("/isos/access")
async def check_access(ctx: Context, path: Annotated[str, Query()]) -> AccessReport:
    return await run_in_threadpool(_report, ctx, path)


@router.post("/isos/access/fix")
async def fix_access(ctx: Context, body: AccessFix) -> AccessReport:
    """Ask the helper to add the ACLs QEMU needs inside the ISO library."""

    def run() -> AccessReport:
        rules.iso_from_a_library(body.path, ctx.config, body.path)
        target = str(confine(body.path, ctx.config))
        ctx.backend.isos.fix_access(target)
        return _report(ctx, body.path)

    return await run_in_threadpool(run)


@router.get("/vms/{uuid}/cdroms")
async def list_cdroms(ctx: Context, uuid: str) -> list[CdromDevice]:
    drives = await run_in_threadpool(ctx.backend.isos.cdroms, uuid)
    return [CdromDevice(target=d.target, bus=d.bus, path=d.path) for d in drives]


@router.put("/vms/{uuid}/cdroms/{target}", status_code=204)
async def change_media(ctx: Context, uuid: str, target: str, body: MediaChange) -> Response:
    """Insert, change or eject the ISO of a CD/DVD drive, live and in the config."""

    def run() -> None:
        # ISO images come from the declared libraries only (rule 5).
        path = str(confine(body.path, ctx.config)) if body.path else None
        if path is not None:
            rules.iso_from_a_library(path, ctx.config, path)
        ctx.backend.hardware.set_media(uuid, target, path)

    await run_in_threadpool(run)
    return Response(status_code=204)
