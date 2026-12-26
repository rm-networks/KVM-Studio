from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field, SecretStr

from ..backend import types as model
from ..backend.profiles import PROFILES
from ..context import Context
from ..services import activity, answers, easy_install
from ..services.install_media import LINUX, System
from .create import Created

router = APIRouter(prefix="/easy-install", tags=["create"])


class Edition(BaseModel):
    index: int
    name: str


class Media(BaseModel):
    system: System
    name: str
    editions: list[Edition]
    # The guest tools go in with the system.
    guest_tools: bool


class EasyInstall(BaseModel):
    iso: str
    name: str
    folder: str = ""
    memory_mib: int = Field(ge=64, le=4 * 1024 * 1024)
    vcpus: int = Field(ge=1, le=512)
    threads: int = Field(default=1, ge=1, le=8)
    disk_gib: int = Field(ge=10, le=16384)
    network: str | None = None
    user: str = Field(max_length=32)
    password: SecretStr = Field(max_length=127)
    # Formats, keyboard and time: "fr-FR".
    region: str
    edition: int = 1
    product_key: SecretStr = SecretStr("")
    ssh: bool = False


@router.get("/regions")
def regions() -> list[str]:
    return list(answers.REGIONS)


@router.get("/media")
def media(ctx: Context, iso: Annotated[str, Query()]) -> Media:
    """What an image installs; easy.unknown_media when it cannot be done unattended."""
    found = easy_install.media(ctx.config, iso)
    tools = found.system in LINUX or easy_install.has_tools(ctx.config)
    editions = [Edition(index=e.index, name=e.name) for e in found.editions]
    return Media(system=found.system, name=found.name, editions=editions, guest_tools=tools)


@router.post("", status_code=201)
def create(ctx: Context, body: EasyInstall) -> Created:
    activity.about(body.name)
    found = easy_install.media(ctx.config, body.iso)
    profile = PROFILES["linux" if found.system in LINUX else found.system]
    vm = model.NewVm(
        name=body.name,
        folder=body.folder,
        profile=profile.id,
        iso=body.iso,
        existing_disk=None,
        disk_gib=body.disk_gib,
        disk_bus=profile.disk_bus,
        disk_format="qcow2",
        preallocate=False,
        memory_mib=body.memory_mib,
        vcpus=body.vcpus,
        threads=body.threads,
        nics=[model.NicChoice(body.network, profile.nic_model)] if body.network else [],
        uefi=profile.uefi,
        secure_boot=profile.secure_boot,
        tpm=profile.tpm,
    )
    wanted = answers.Answers(
        user=body.user,
        password=body.password.get_secret_value(),
        computer=answers.computer_name(body.name),
        region=body.region,
        edition=body.edition,
        product_key=body.product_key.get_secret_value().strip().upper(),
        ssh=body.ssh,
        time_zone=answers.host_time_zone(),
    )
    return Created(uuid=easy_install.create(ctx.backend, ctx.config, vm, wanted))
