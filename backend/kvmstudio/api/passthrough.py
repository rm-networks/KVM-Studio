"""What a VM gets of the host for itself: PCI devices, shared folders. The owner only."""

from __future__ import annotations

from fastapi import APIRouter, Response
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from ..context import Context

router = APIRouter(tags=["passthrough"])


class PciDevice(BaseModel):
    address: str
    name: str
    kind: str


class PciGroup(BaseModel):
    id: int
    devices: list[PciDevice]
    in_use: list[str]
    vms: list[str]


class PciChoice(BaseModel):
    group: int


class SharedFolder(BaseModel):
    name: str
    path: str
    read_only: bool
    as_root: bool


class NewFolder(BaseModel):
    name: str
    path: str
    read_only: bool = False


class Passthrough(BaseModel):
    pci: list[PciDevice]
    folders: list[SharedFolder]


@router.get("/pci")
async def pci_groups(ctx: Context) -> list[PciGroup]:
    """The devices of the host, by groups that go together."""
    found = await run_in_threadpool(ctx.backend.pci.groups)
    return [
        PciGroup(
            id=g.id,
            devices=[PciDevice.model_validate(d, from_attributes=True) for d in g.devices],
            in_use=g.in_use,
            vms=[name for _uuid, name in g.vms],
        )
        for g in found
    ]


@router.get("/vms/{uuid}/passthrough")
async def of_vm(ctx: Context, uuid: str) -> Passthrough:
    def read() -> Passthrough:
        return Passthrough.model_validate(
            {"pci": ctx.backend.pci.of_vm(uuid), "folders": ctx.backend.folders.all(uuid)},
            from_attributes=True,
        )

    return await run_in_threadpool(read)


@router.post("/vms/{uuid}/passthrough/pci", status_code=204)
async def add_pci(ctx: Context, uuid: str, body: PciChoice) -> Response:
    await run_in_threadpool(ctx.backend.pci.add, uuid, body.group)
    return Response(status_code=204)


@router.delete("/vms/{uuid}/passthrough/pci/{address}", status_code=204)
async def remove_pci(ctx: Context, uuid: str, address: str) -> Response:
    await run_in_threadpool(ctx.backend.pci.remove, uuid, address)
    return Response(status_code=204)


@router.post("/vms/{uuid}/passthrough/folders", status_code=201)
async def add_folder(ctx: Context, uuid: str, body: NewFolder) -> SharedFolder:
    added = await run_in_threadpool(
        lambda: ctx.backend.folders.add(
            ctx.config, uuid, body.name, body.path, read_only=body.read_only
        )
    )
    return SharedFolder.model_validate(added, from_attributes=True)


@router.delete("/vms/{uuid}/passthrough/folders/{name}", status_code=204)
async def remove_folder(ctx: Context, uuid: str, name: str) -> Response:
    await run_in_threadpool(ctx.backend.folders.remove, uuid, name)
    return Response(status_code=204)
