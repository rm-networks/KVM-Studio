from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from ..context import Context

router = APIRouter(prefix="/vms", tags=["console"])


class DisplayInfo(BaseModel):
    # What the running VM offers right now, and what its config will offer.
    live: list[str]
    config: list[str]
    clipboard: bool  # qemu-vdagent channel with copy/paste
    # Same, in the config: the running VM gets it at next boot.
    clipboard_config: bool
    # Turned off on purpose in Options > Isolation: no offer to turn it on.
    clipboard_isolated: bool = False
    active: bool
    # A serial console (firewalls, appliances), opened at /api/vms/{uuid}/serial.
    serial: bool = False


class DisplayChange(BaseModel):
    restart_required: bool


@router.get("/{uuid}/display")
async def display(ctx: Context, uuid: str) -> DisplayInfo:
    state = await run_in_threadpool(ctx.backend.display.info, uuid)
    return DisplayInfo(
        live=state.live,
        config=state.config,
        clipboard=state.clipboard,
        clipboard_config=state.clipboard_config,
        clipboard_isolated=state.clipboard_isolated,
        active=state.active,
        serial=state.serial,
    )


async def _enable_console(ctx: Context, uuid: str) -> DisplayChange:
    restart = await run_in_threadpool(ctx.backend.display.enable_console, uuid)
    return DisplayChange(restart_required=restart)


@router.post("/{uuid}/display/vnc")
async def add_vnc(ctx: Context, uuid: str) -> DisplayChange:
    """Add a listen-less VNC display next to the existing ones (SPICE stays)."""
    return await _enable_console(ctx, uuid)


@router.post("/{uuid}/display/clipboard")
async def enable_clipboard(ctx: Context, uuid: str) -> DisplayChange:
    """Copy and paste for a VM whose agent port belongs to SPICE, or that has none.

    The console needs a VNC display too: a SPICE-only VM gets one, SPICE stays.
    """
    return await _enable_console(ctx, uuid)
