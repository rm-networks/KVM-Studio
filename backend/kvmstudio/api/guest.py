from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ..backend import BackendError
from ..backend.types import WINDOWS_INSTALLER, GuestFamily, VirtioState
from ..context import AppContext, Context
from ..services import guest_files
from ..services.unfinished import Leftovers
from . import copies
from .clone import TaskInfo

router = APIRouter(prefix="/vms", tags=["guest"])


class GuestToolsInfo(BaseModel):
    active: bool
    family: GuestFamily | None
    agent: bool
    # The tools CD is in a drive (put back the previous media with eject).
    inserted: bool
    # The virtio-win ISO of the Preferences, as configured, and what is wrong with it.
    virtio_win: str | None
    virtio_state: VirtioState
    linux_command: str


class InsertRequest(BaseModel):
    family: GuestFamily


class InsertResult(BaseModel):
    drive: str
    # The drive or the agent channel is only in the config yet: power the VM
    # off and start it again (a reboot inside the guest is not enough).
    restart_required: bool
    # Windows: virtio-win-guest-tools.exe is on the CD.
    installer: str | None


class EjectResult(BaseModel):
    drives: list[str]


class SendFile(BaseModel):
    # Files and folders of this computer, and a folder of the guest.
    paths: list[Annotated[str, Field(max_length=4096)]] = Field(min_length=1, max_length=200)
    folder: str = Field(max_length=1024)
    replace: bool = False


class FetchFile(BaseModel):
    # Files of the guest, and a folder of this computer.
    paths: list[Annotated[str, Field(max_length=1024)]] = Field(min_length=1, max_length=200)
    folder: str = Field(max_length=4096)


class AgentStatus(BaseModel):
    responding: bool


def installer_of(family: GuestFamily) -> str | None:
    return WINDOWS_INSTALLER if family == "windows" else None


@router.get("/{uuid}/guest-tools")
async def info(ctx: Context, uuid: str) -> GuestToolsInfo:
    state = await run_in_threadpool(ctx.backend.guest_tools.state, ctx.config, uuid)
    return GuestToolsInfo(
        active=state.active,
        family=state.family,
        agent=state.agent,
        inserted=state.inserted,
        virtio_win=state.virtio_win,
        virtio_state=state.virtio_state,
        linux_command=state.linux_command,
    )


@router.post("/{uuid}/guest-tools")
async def insert(ctx: Context, uuid: str, body: InsertRequest) -> InsertResult:
    drive, restart = await run_in_threadpool(
        ctx.backend.guest_tools.insert, ctx.config, uuid, body.family
    )
    return InsertResult(drive=drive, restart_required=restart, installer=installer_of(body.family))


@router.post("/{uuid}/guest-tools/eject")
async def eject(ctx: Context, uuid: str) -> EjectResult:
    return EjectResult(drives=await run_in_threadpool(ctx.backend.guest_tools.eject, uuid))


@router.get("/{uuid}/agent")
async def agent(ctx: Context, uuid: str) -> AgentStatus:
    responding = await run_in_threadpool(ctx.backend.guest_tools.agent_responds, uuid)
    return AgentStatus(responding=responding)


def guest_agent(ctx: AppContext, uuid: str) -> guest_files.AgentFiles:
    def ask(command: str, arguments: dict[str, Any]) -> Any:
        try:
            return ctx.backend.guest_tools.ask_agent(uuid, command, arguments)
        except BackendError as exc:
            if exc.code != "guest.refused":
                raise
            raise guest_files.refusal(exc.detail) from exc

    return guest_files.AgentFiles(ask)


@router.post("/{uuid}/files/send", status_code=202)
def send_file(ctx: Context, request: Request, uuid: str, body: SendFile) -> TaskInfo:
    """Copy files and folders of this computer into the guest: follow /tasks/{id}."""
    files = guest_agent(ctx, uuid)
    target = ctx.backend.vms.record(uuid).summary.name
    paths = [Path(p).expanduser() for p in body.paths]

    def build(cut: Leftovers | None) -> copies.Job:
        # What was cut may have put some of its files in place.
        replace = body.replace or cut is not None
        return guest_files.prepare_send(files, paths, body.folder, replace=replace, vm=uuid)

    return copies.start(request, "guest_files", body, target, build)


@router.post("/{uuid}/files/fetch", status_code=202)
def fetch_file(ctx: Context, request: Request, uuid: str, body: FetchFile) -> TaskInfo:
    """Copy files of the guest to this computer: follow /tasks/{id}."""
    files = guest_agent(ctx, uuid)
    target = ctx.backend.vms.record(uuid).summary.name
    folder = Path(body.folder).expanduser()

    def build(_cut: Leftovers | None) -> copies.Job:
        return guest_files.prepare_fetch(files, body.paths, folder, vm=uuid)

    return copies.start(request, "guest_files", body, target, build)
