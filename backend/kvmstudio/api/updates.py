from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from .. import __version__
from ..context import Context
from ..errors import ApiException
from ..services import updates
from .clone import TaskInfo, task_info

router = APIRouter(prefix="/updates", tags=["updates"])


class UpdateState(BaseModel):
    current: str
    # On the disk: another one once it was updated, until KVM Studio starts again.
    installed: str
    # "" until the project answered once.
    latest: str
    newer: bool
    # Seconds since 1970, 0 when never checked.
    checked: float
    automatic: bool
    page: str
    # How it is updated: the repository of the system, the setup for Windows, or by hand.
    way: Literal["repository", "setup", "page"]
    # What to type in a terminal, when there is something to type.
    command: str
    running: bool
    failed: bool


def _state(ctx: Context, request: Request, known: updates.Known | None = None) -> UpdateState:
    known = known or request.app.state.updates.known()
    platform = ctx.backend.platform
    progress = platform.update_progress()
    return UpdateState(
        current=__version__,
        installed=updates.installed_version(),
        latest=known.latest,
        newer=known.newer,
        checked=known.checked,
        automatic=ctx.config.updates.check,
        page=updates.page_of(known.latest) if known.latest else f"{updates.PROJECT}/releases",
        way=platform.update_way(),
        command=platform.update_command(),
        running=progress == "running",
        failed=progress == "failed",
    )


@router.get("")
async def state(ctx: Context, request: Request) -> UpdateState:
    return await run_in_threadpool(_state, ctx, request)


@router.post("/check")
async def check(ctx: Context, request: Request) -> UpdateState:
    def run() -> UpdateState:
        return _state(ctx, request, request.app.state.updates.check())

    return await run_in_threadpool(run)


@router.post("/install", status_code=202)
async def install(ctx: Context, request: Request) -> TaskInfo:
    """Update from the repository (password asked by the system) or with the setup."""
    known: updates.Known = await run_in_threadpool(request.app.state.updates.known)
    if not known.newer:
        raise ApiException(409, "update.none", "KVM Studio is up to date")
    if ctx.backend.platform.update_way() == "page":
        raise ApiException(409, "update.by_hand", updates.page_of(known.latest))
    work = ctx.backend.platform.update_to(known.latest)
    return task_info(request.app.state.tasks.start("update", work, known.latest))
