from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from ..services import server_folders

router = APIRouter(prefix="/server-folders", tags=["library"])


class Filing(BaseModel):
    servers: list[str] = Field(min_length=1, max_length=1000)
    # Empty: out of any folder.
    folder: str = Field(max_length=64)


@router.get("")
def folders() -> dict[str, str]:
    """The folder of each server that has one."""
    return server_folders.load()


@router.put("")
def file_in(request: Request, body: Filing) -> dict[str, str]:
    state = request.app.state
    kinds = (
        state.pve_servers,
        state.esxi_servers,
        state.peers,
        *state.plugins.server_types().values(),
    )
    known = {server.id for kind in kinds for server in kind.all()}
    server_folders.file_in(body.servers, body.folder, known)
    return server_folders.load()
