from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from .. import rules
from ..auth.roles import check_guest_networks, only_vms
from ..backend.profiles import NicModel
from ..backend.types import MAX_GIB, MAX_NOTES, MAX_VLANS
from ..backend.types import Drive as DriveInfo
from ..backend.types import Nic as NicInfo
from ..context import Context
from ..errors import ApiException
from ..paths import confine
from ..services.templates import refuse_template

router = APIRouter(prefix="/vms", tags=["hardware"])


class Drive(BaseModel):
    target: str
    bus: str
    path: str | None
    format: str | None


class Nic(BaseModel):
    mac: str
    network: str | None
    model: str
    target: str | None
    connected: bool
    # One: the VLAN it is in. Several: those it carries, tagged.
    vlans: list[int] = []


class Hardware(BaseModel):
    memory_mib: int
    vcpus: int
    # Of each core; vcpus counts them all.
    threads: int
    active: bool
    disks: list[Drive]
    cdroms: list[Drive]
    nics: list[Nic]


class CpuMemory(BaseModel):
    memory_mib: int = Field(ge=64, le=4 * 1024 * 1024)
    vcpus: int = Field(ge=1, le=512)
    threads: int | None = Field(default=None, ge=1, le=8)


class NicCreate(BaseModel):
    network: str
    model: NicModel = "virtio"


class NicChange(BaseModel):
    network: str | None = None
    model: NicModel | None = None
    connected: bool | None = None
    vlans: list[int] | None = Field(default=None, max_length=MAX_VLANS)


class CdromCreate(BaseModel):
    path: str | None = None


class Notes(BaseModel):
    notes: str = Field(max_length=MAX_NOTES)


class Changed(BaseModel):
    restart_required: bool


def _drive(d: DriveInfo) -> Drive:
    return Drive(target=d.target, bus=d.bus, path=d.path, format=d.format)


def _nic(n: NicInfo) -> Nic:
    return Nic(
        mac=n.mac,
        network=n.network,
        model=n.model,
        target=n.target,
        connected=n.connected,
        vlans=list(n.vlans),
    )


@router.get("/{uuid}/hardware")
async def get(ctx: Context, uuid: str) -> Hardware:
    hw = await run_in_threadpool(ctx.backend.hardware.get, uuid)
    return Hardware(
        memory_mib=hw.memory_mib,
        vcpus=hw.vcpus,
        threads=hw.threads,
        active=hw.active,
        disks=[_drive(d) for d in hw.disks],
        cdroms=[_drive(d) for d in hw.cdroms],
        nics=[_nic(n) for n in hw.nics],
    )


@router.put("/{uuid}/hardware/cpu-memory")
async def cpu_memory(ctx: Context, uuid: str, body: CpuMemory) -> Changed:
    restart = await run_in_threadpool(
        ctx.backend.hardware.set_cpu_memory, uuid, body.memory_mib, body.vcpus, body.threads
    )
    return Changed(restart_required=restart)


@router.put("/{uuid}/notes", status_code=204)
async def set_notes(ctx: Context, uuid: str, body: Notes) -> Response:
    await run_in_threadpool(ctx.backend.hardware.set_notes, uuid, body.notes)
    return Response(status_code=204)


@router.post("/{uuid}/nics", status_code=201)
async def add_nic(ctx: Context, request: Request, uuid: str, body: NicCreate) -> Nic:
    await run_in_threadpool(check_guest_networks, request, [body.network])
    nic = await run_in_threadpool(ctx.backend.hardware.add_nic, uuid, body.network, body.model)
    return _nic(nic)


@router.patch("/{uuid}/nics/{mac}")
async def change_nic(
    ctx: Context, request: Request, uuid: str, mac: str, body: NicChange
) -> Changed:
    await run_in_threadpool(check_guest_networks, request, [body.network])
    restart = await run_in_threadpool(
        lambda: ctx.backend.hardware.update_nic(
            uuid,
            mac,
            network=body.network,
            model=body.model,
            connected=body.connected,
            vlans=None if body.vlans is None else tuple(body.vlans),
        )
    )
    return Changed(restart_required=restart)


class NewMac(BaseModel):
    mac: str


@router.post("/{uuid}/nics/{mac}/new-mac")
async def new_mac(ctx: Context, uuid: str, mac: str) -> NewMac:
    return NewMac(mac=await run_in_threadpool(ctx.backend.hardware.new_mac, uuid, mac))


@router.delete("/{uuid}/nics/{mac}", status_code=204)
async def remove_nic(ctx: Context, uuid: str, mac: str) -> Response:
    await run_in_threadpool(ctx.backend.hardware.remove_nic, uuid, mac)
    return Response(status_code=204)


def _add_cdrom(ctx: Context, uuid: str, iso: str | None) -> bool:
    """A new CD drive, empty or holding an image of an ISO library."""
    path = None
    if iso:
        path = str(confine(iso, ctx.config))
        rules.iso_from_a_library(path, ctx.config, iso)
    return ctx.backend.hardware.add_cdrom(uuid, path)[1]


@router.post("/{uuid}/cdroms", status_code=201)
async def add_cdrom(ctx: Context, uuid: str, body: CdromCreate) -> Changed:
    restart = await run_in_threadpool(_add_cdrom, ctx, uuid, body.path)
    return Changed(restart_required=restart)


@router.delete("/{uuid}/cdroms/{target}")
async def remove_cdrom(ctx: Context, uuid: str, target: str) -> Changed:
    restart = await run_in_threadpool(ctx.backend.hardware.remove_cdrom, uuid, target)
    return Changed(restart_required=restart)


class DiskSize(BaseModel):
    target: str
    path: str
    capacity: int
    allocation: int
    expandable: bool
    deletable: bool


class DiskExpand(BaseModel):
    gib: int = Field(gt=0)


@router.get("/{uuid}/disks/{target}")
async def disk_size(ctx: Context, uuid: str, target: str) -> DiskSize:
    found = await run_in_threadpool(ctx.backend.disks.size, ctx.config, uuid, target)
    return DiskSize.model_validate(found, from_attributes=True)


@router.post("/{uuid}/disks/{target}/expand")
async def expand_disk(ctx: Context, uuid: str, target: str, body: DiskExpand) -> DiskSize:
    await run_in_threadpool(refuse_template, ctx.backend, uuid)
    found = await run_in_threadpool(ctx.backend.disks.expand, ctx.config, uuid, target, body.gib)
    return DiskSize.model_validate(found, from_attributes=True)


class DiskCreate(BaseModel):
    """A new disk of size_gib, or the existing file at path."""

    bus: Literal["virtio", "sata", "scsi"] = "virtio"
    size_gib: int = Field(default=0, ge=0, le=MAX_GIB)
    format: Literal["qcow2", "raw"] = "qcow2"
    existing: str | None = None


class AddedDisk(BaseModel):
    target: str
    path: str


class RemovedDisk(BaseModel):
    deleted: list[str]


@router.get("/{uuid}/disks-folder")
async def disks_folder(ctx: Context, uuid: str) -> dict[str, str]:
    folder = await run_in_threadpool(ctx.backend.disks.default_dir, ctx.config, uuid)
    return {"path": str(folder)}


@router.post("/{uuid}/disks", status_code=201)
async def add_disk(ctx: Context, request: Request, uuid: str, body: DiskCreate) -> AddedDisk:
    if body.existing and only_vms(request) is not None:
        raise ApiException(403, "auth.limited", "This account only makes new disks")
    await run_in_threadpool(refuse_template, ctx.backend, uuid)
    added = await run_in_threadpool(
        lambda: ctx.backend.disks.add(
            ctx.config,
            uuid,
            bus=body.bus,
            size_gib=body.size_gib,
            fmt=body.format,
            existing=body.existing,
            # A guest picks an existing disk only inside the library.
            confined=getattr(request.state, "role", "owner") != "owner",
        )
    )
    return AddedDisk(target=added.target, path=added.path)


@router.delete("/{uuid}/disks/{target}")
async def remove_disk(
    ctx: Context, uuid: str, target: str, delete_file: bool = False
) -> RemovedDisk:
    await run_in_threadpool(refuse_template, ctx.backend, uuid)
    deleted = await run_in_threadpool(
        lambda: ctx.backend.disks.remove(ctx.config, uuid, target, delete_file=delete_file)
    )
    return RemovedDisk(deleted=deleted)
