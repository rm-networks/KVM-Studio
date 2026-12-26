from __future__ import annotations

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from .. import __version__
from ..auth.roles import check_guest_networks
from ..backend import types as model
from ..backend.profiles import PROFILES, DiskBus, Family, NicModel, guess_profile
from ..context import Context
from ..paths import library_root
from ..services import activity, host_summary

router = APIRouter(tags=["create"])


class ProfileInfo(BaseModel):
    id: str
    family: Family
    memory_mib: int
    vcpus: int
    disk_gib: int
    disk_bus: DiskBus
    nic_model: NicModel
    nics: int
    uefi: bool
    secure_boot: bool
    tpm: bool
    serial: bool
    nested: bool


class HostInfo(BaseModel):
    cpus: int  # threads: what runs at the same time
    cores: int | None
    memory_mib: int
    disk_buses: list[DiskBus]
    nic_models: list[NicModel]
    uefi: bool
    secure_boot: bool
    tpm: bool


class Guess(BaseModel):
    profile: str


class NicChoice(BaseModel):
    network: str
    model: NicModel


class NewVmRequest(BaseModel):
    name: str
    folder: str = ""
    profile: str
    iso: str | None = None
    existing_disk: str | None = None
    existing_mode: model.ExistingMode = "in_place"
    disk_gib: int = Field(ge=0, le=16384)
    disk_bus: DiskBus
    disk_format: str = "qcow2"
    preallocate: bool = False
    memory_mib: int = Field(ge=64, le=4 * 1024 * 1024)
    vcpus: int = Field(ge=1, le=512)
    threads: int = Field(default=1, ge=1, le=8)
    nics: list[NicChoice] = []
    uefi: bool = True
    secure_boot: bool = False
    tpm: bool = False
    start: bool = False


class Created(BaseModel):
    uuid: str


@router.get("/profiles")
def profiles() -> list[ProfileInfo]:
    return [
        ProfileInfo(
            id=p.id,
            family=p.family,
            memory_mib=p.memory_mib,
            vcpus=p.vcpus,
            disk_gib=p.disk_gib,
            disk_bus=p.disk_bus,
            nic_model=p.nic_model,
            nics=p.nics,
            uefi=p.uefi,
            secure_boot=p.secure_boot,
            tpm=p.tpm,
            serial=p.serial,
            nested=p.nested,
        )
        for p in PROFILES.values()
    ]


@router.get("/profiles/guess")
def guess(iso: Annotated[str, Query()]) -> Guess:
    return Guess(profile=guess_profile(iso.replace("\\", "/").rsplit("/", 1)[-1]))


@router.get("/host")
async def host(ctx: Context) -> HostInfo:
    hw = await run_in_threadpool(ctx.backend.host.hardware)
    return HostInfo(
        cpus=hw.cpus,
        cores=hw.cores,
        memory_mib=hw.memory_mib,
        disk_buses=hw.disk_buses,
        nic_models=hw.nic_models,
        uefi=hw.uefi,
        secure_boot=hw.secure_boot,
        tpm=hw.tpm,
    )


class HostProcessor(BaseModel):
    model: str
    cores: int | None
    threads: int | None


class HostUsage(BaseModel):
    cpu_percent: float
    memory_used: int
    memory_total: int
    disk_used: int
    disk_total: int
    processor: HostProcessor
    # Bytes received and sent a second.
    network: tuple[int, int] | None


@router.get("/host/usage")
async def host_usage(ctx: Context) -> HostUsage:
    """What the host uses now; the disk is the one the VMs are created on."""
    root = library_root(ctx.config)
    folder = root if root is not None and root.is_dir() else Path.home()
    found = await run_in_threadpool(ctx.backend.platform.usage, folder)
    return HostUsage.model_validate(found, from_attributes=True)


class HostRoom(BaseModel):
    name: str
    used: int
    total: int


class HostSummary(BaseModel):
    """What a guest may know of the host: no path, no user, no program."""

    version: str
    cpu_model: str
    cpus: int
    cpu_cores: int | None
    cpu_percent: float
    memory_used: int
    memory_total: int
    # The disk of the system, then the places of the VMs and of the ISO images.
    disk_used: int
    disk_total: int
    uptime: int
    storages: list[HostRoom]


@router.get("/host/summary")
def host_state(ctx: Context) -> HostSummary:
    found = host_summary.usage(ctx.backend)
    return HostSummary(
        version=__version__,
        cpu_model=found.processor.model,
        cpus=found.processor.threads or 0,
        cpu_cores=found.processor.cores,
        cpu_percent=found.cpu_percent,
        memory_used=found.memory_used,
        memory_total=found.memory_total,
        disk_used=found.disk_used,
        disk_total=found.disk_total,
        uptime=found.uptime,
        storages=[
            HostRoom(name=r.name, used=r.used, total=r.total)
            for r in host_summary.rooms(ctx.config)
        ],
    )


@router.post("/vms", status_code=201)
async def create_vm(ctx: Context, request: Request, body: NewVmRequest) -> Created:
    activity.about(body.name)
    await run_in_threadpool(check_guest_networks, request, [n.network for n in body.nics])
    vm = model.NewVm(
        name=body.name,
        folder=body.folder,
        profile=body.profile,
        iso=body.iso,
        existing_disk=body.existing_disk,
        disk_gib=body.disk_gib,
        disk_bus=body.disk_bus,
        disk_format=body.disk_format,
        preallocate=body.preallocate,
        memory_mib=body.memory_mib,
        vcpus=body.vcpus,
        threads=body.threads,
        nics=[model.NicChoice(n.network, n.model) for n in body.nics],
        uefi=body.uefi,
        secure_boot=body.secure_boot,
        tpm=body.tpm,
        start=body.start,
        existing_mode=body.existing_mode,
        confined=getattr(request.state, "role", "owner") != "owner",
    )
    uuid = await run_in_threadpool(ctx.backend.creation.create, ctx.config, vm)
    return Created(uuid=uuid)
