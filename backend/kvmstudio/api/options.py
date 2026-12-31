from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from ..backend import types as model
from ..backend.profiles import VideoModel
from ..backend.types import BootKind, CrashAction, Firmware, RebootAction
from ..context import Context

router = APIRouter(prefix="/vms", tags=["options"])


class BootDevice(BaseModel):
    kind: BootKind
    id: str
    detail: str
    enabled: bool


class Options(BaseModel):
    name: str
    profile: str | None
    active: bool
    installed: bool
    autostart: bool
    on_reboot: str
    on_crash: str
    firmware: Firmware
    secure_boot: bool
    tpm: bool
    boot_menu: bool
    boot: list[BootDevice]
    clipboard: bool
    video: str
    video_models: list[VideoModel]
    serial: bool
    nested: bool | None
    reset_nvram_pending: bool
    notes: str


class BootEntry(BaseModel):
    kind: BootKind
    id: str
    enabled: bool


class OptionsChange(BaseModel):
    profile: str | None = None
    autostart: bool | None = None
    on_reboot: RebootAction | None = None
    on_crash: CrashAction | None = None
    firmware: Literal["uefi", "bios"] | None = None
    secure_boot: bool | None = None
    tpm: bool | None = None
    boot_menu: bool | None = None
    boot: list[BootEntry] | None = None
    clipboard: bool | None = None
    video: VideoModel | None = None
    serial: bool | None = None
    nested: bool | None = None
    confirmed: bool = False


class Changed(BaseModel):
    restart_required: bool


@router.get("/{uuid}/options")
async def get_options(ctx: Context, uuid: str) -> Options:
    found = await run_in_threadpool(ctx.backend.options.get, uuid)
    return Options.model_validate(
        {
            **{k: getattr(found, k) for k in Options.model_fields if k != "boot"},
            "boot": [BootDevice.model_validate(b, from_attributes=True) for b in found.boot],
        }
    )


@router.put("/{uuid}/options")
async def set_options(ctx: Context, uuid: str, body: OptionsChange) -> Changed:
    change = model.OptionsChange(
        **body.model_dump(exclude={"boot"}),
        boot=[(b.kind, b.id, b.enabled) for b in body.boot] if body.boot is not None else None,
    )
    restart = await run_in_threadpool(ctx.backend.options.update, uuid, change)
    return Changed(restart_required=restart)
