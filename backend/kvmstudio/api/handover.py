"""A VM given to, or taken from, another KVM Studio (F-123).

Open to a guest of LAN sharing, which is what the other KVM Studio is here: a
guest already makes VMs, and reads the disks of those there are through their
console. Nothing here names a file of this computer.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ..auth.roles import check_guest_networks
from ..backend.profiles import DiskBus
from ..context import Context
from ..errors import ApiException
from ..services import activity
from ..services.copies import Source, SourceDisk
from ..services.handover import BLOCK, MAX_DISKS, MAX_FIRMWARE, Handover, Handovers
from ..services.tasks import TaskRegistry
from .clone import TaskInfo, task_info
from .vms import VmName

router = APIRouter(prefix="/handover", tags=["handover"])


class HandedDisk(BaseModel):
    bus: DiskBus
    # Bytes the VM sees.
    size: int = Field(gt=0, le=2**50)


class HandedVm(BaseModel):
    """A VM as one KVM Studio describes it to another."""

    name: str = Field(max_length=255)
    ostype: str = Field(max_length=32)
    memory_mib: int = Field(ge=16, le=4 * 1024 * 1024)
    vcpus: int = Field(ge=1, le=512)
    uefi: bool
    secure_boot: bool
    tpm: bool
    notes: str = Field(default="", max_length=8192)
    nics: list[Annotated[str, Field(max_length=16)]] = Field(max_length=32)
    disks: list[HandedDisk] = Field(min_length=1, max_length=MAX_DISKS)
    # Unknown before 1.3.5.
    template: bool = False


class GiveRequest(BaseModel):
    uuid: str = Field(max_length=64)


class Given(BaseModel):
    id: str
    vm: HandedVm
    # Another value once the VM has run: what was copied of it before is worth nothing.
    version: str = ""


class TakeRequest(BaseModel):
    vm: HandedVm
    name: VmName
    folder: str = Field(default="", max_length=1024)
    network: str | None = Field(default=None, max_length=64)


class Taken(BaseModel):
    id: str
    # Bytes held of each disk.
    held: list[int]


class FinishRequest(BaseModel):
    # SHA-256 of each disk, in their order.
    digests: list[Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]] = Field(max_length=MAX_DISKS)


def _all(request: Request) -> Handovers:
    handovers: Handovers = request.app.state.handovers
    return handovers


def _described(source: Source) -> HandedVm:
    return HandedVm(
        name=source.name,
        ostype=source.ostype,
        memory_mib=source.memory_mib,
        vcpus=source.sockets * source.cores,
        uefi=source.uefi,
        secure_boot=source.secure_boot,
        tpm=source.tpm,
        notes=source.notes[:8192],
        nics=source.nics,
        disks=[HandedDisk(bus=d.bus, size=d.size) for d in source.disks],
        template=source.template,
    )


@router.post("/out", status_code=201)
def give(ctx: Context, request: Request, body: GiveRequest) -> Given:
    """What a VM is; its disks are asked one by one."""
    confined = getattr(request.state, "role", "owner") != "owner"
    found = _all(request).give(ctx.backend, ctx.config, body.uuid, confined=confined)
    activity.about(found.source.name)
    # Its paths are the business of this computer.
    version = hashlib.sha256(found.source.version.encode()).hexdigest()
    return Given(id=found.id, vm=_described(found.source), version=version)


@router.post("/out/{id_}/disks/{number}", status_code=202)
def write_disk(request: Request, id_: str, number: int) -> TaskInfo:
    """Write a disk to be read: follow /tasks/{id}, which ends with its size and digest."""
    found = _all(request).get(id_)
    registry: TaskRegistry = request.app.state.tasks
    return task_info(registry.start("handover", _all(request).write_disk(found, number)))


def _blocks(handovers: Handovers, found: Handover, path: Path, offset: int) -> Iterator[bytes]:
    with path.open("rb") as file:
        file.seek(offset)
        while block := file.read(BLOCK):
            handovers.get(found.id)  # still wanted, however long it takes
            yield block


@router.get("/out/{id_}/disks/{number}", response_class=StreamingResponse)
def read_disk(
    request: Request, id_: str, number: int, offset: Annotated[int, Query(ge=0)] = 0
) -> Response:
    """The file of a disk, from this byte on."""
    found = _all(request).get(id_)
    path = found.disk(number)
    if not path.is_file():
        raise ApiException(404, "handover.not_found", f"disk {number} is not written yet")
    left = max(0, path.stat().st_size - offset)
    return StreamingResponse(
        _blocks(_all(request), found, path, offset),
        media_type="application/octet-stream",
        headers={"Content-Length": str(left)},
    )


@router.get("/out/{id_}/firmware", response_class=Response)
def read_firmware(request: Request, id_: str) -> Response:
    """The UEFI variables; 204 when they cannot be taken elsewhere."""
    found = _all(request).get(id_)
    if found.source.firmware is None or not found.source.firmware(found.firmware):
        return Response(status_code=204)
    return Response(found.firmware.read_bytes(), media_type="application/octet-stream")


@router.post("/in", status_code=201)
def take(ctx: Context, request: Request, body: TakeRequest) -> Taken:
    """Whether this VM can be made here; its disks are sent next."""
    activity.about(body.name)
    check_guest_networks(request, [body.network])
    vm = body.vm

    def firmware(file: Path) -> bool:
        if not found.firmware.is_file():
            return False
        found.firmware.replace(file)
        return True

    def nothing(*_args: object) -> None:
        raise AssertionError("replaced by what is received")

    source = Source(
        host="",
        name=body.name,
        ostype=vm.ostype,
        memory_mib=vm.memory_mib,
        sockets=1,
        cores=vm.vcpus,
        uefi=vm.uefi,
        secure_boot=vm.secure_boot,
        tpm=vm.tpm,
        notes=vm.notes,
        nics=vm.nics,
        disks=[SourceDisk(d.bus, d.size, nothing) for d in vm.disks],
        template=vm.template,
        firmware=firmware,
    )
    found = _all(request).take(
        ctx.backend, ctx.config, source, name=body.name, folder=body.folder, network=body.network
    )
    return Taken(id=found.id, held=_all(request).held(found))


@router.get("/in/{id_}")
def held(request: Request, id_: str) -> Taken:
    """How much came, to go on after a connection broke."""
    found = _all(request).get(id_)
    return Taken(id=found.id, held=_all(request).held(found))


@router.put("/in/{id_}/disks/{number}", status_code=204)
async def receive(
    request: Request, id_: str, number: int, offset: Annotated[int, Query(ge=0)]
) -> Response:
    """A piece of a disk; it goes after those already there."""
    data = await request.body()  # bounded by BodyLimit
    found = _all(request).get(id_)
    await run_in_threadpool(_all(request).receive, found, number, offset, data)
    return Response(status_code=204)


@router.put("/in/{id_}/firmware", status_code=204)
async def receive_firmware(request: Request, id_: str) -> Response:
    data = await request.body()
    found = _all(request).get(id_)
    if found.make is None or len(data) > MAX_FIRMWARE:
        raise ApiException(409, "handover.busy", "Nothing is expected")
    await run_in_threadpool(found.firmware.write_bytes, data)
    return Response(status_code=204)


@router.post("/in/{id_}/finish", status_code=202)
def finish(request: Request, id_: str, body: FinishRequest) -> TaskInfo:
    """Compare what came with its digests, then make the VM: follow /tasks/{id}."""
    found = _all(request).get(id_)
    activity.about(found.source.name)
    registry: TaskRegistry = request.app.state.tasks
    return task_info(registry.start("handover", _all(request).finish(found, body.digests)))


@router.delete("/{way}/{id_}", status_code=204)
def close(request: Request, way: Literal["in", "out"], id_: str) -> Response:
    """The other side is done, or gave up: the files that waited here go."""
    _all(request).close(id_)
    return Response(status_code=204)
