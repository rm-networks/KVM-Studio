from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from ..services import server_folders

router = APIRouter(prefix="/server-folders", tags=["library"])


class Filing(BaseModel):
    servers: list[str] = Field(min_length=1, max_length=1000)
    # Empty: out of any folder.
    folder: str = Field(max_length=64)


class Order(BaseModel):
    servers: list[str] = Field(max_length=1000)


@router.get("")
def folders() -> dict[str, str]:
    """The folder of each server that has one."""
    return server_folders.load()


def _known(request: Request) -> set[str]:
    state = request.app.state
    kinds = (
        state.pve_servers,
        state.pdm_servers,
        state.esxi_servers,
        state.peers,
        *state.plugins.server_types().values(),
    )
    found = {server.id for kind in kinds for server in kind.all()}
    return found | {f"{manager}.{name}" for manager, name, _ in state.pdm_servers.remotes()}


@router.put("")
def file_in(request: Request, body: Filing) -> dict[str, str]:
    server_folders.file_in(body.servers, body.folder, _known(request))
    return server_folders.load()


class Closed(BaseModel):
    nodes: list[Annotated[str, Field(max_length=300)]] = Field(max_length=2000)


@router.get("/closed")
def closed() -> list[str]:
    """What is folded up in the library: servers, their hosts, folders."""
    return server_folders.closed()


@router.put("/closed", status_code=204)
def close(body: Closed) -> Response:
    server_folders.close(body.nodes)
    return Response(status_code=204)


@router.get("/order")
def order() -> list[str]:
    """The servers in the order they were given; the others come after."""
    return server_folders.order()


@router.put("/order", status_code=204)
def put_in_order(request: Request, body: Order) -> Response:
    server_folders.put_in_order(body.servers, _known(request))
    return Response(status_code=204)
