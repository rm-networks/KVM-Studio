"""The servers themselves: resources, disc images, networks, tasks, shell (owner only)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from ..context import Context
from ..pve import node as nodes
from ..pve import transfer
from ..pve import vms as remote
from ..pve.client import PveClient
from ..pve.servers import Servers
from ..services.tasks import TaskRegistry
from .clone import TaskInfo, task_info

router = APIRouter(prefix="/pve/servers/{server_id}", tags=["pve"])


class PveStorageUse(BaseModel):
    name: str
    type: str
    content: list[str]
    used: int
    total: int
    shared: bool


class PveUsage(BaseModel):
    version: str
    cpu_model: str
    cpus: int
    cpu_cores: int | None
    cpu_percent: float
    memory_used: int
    memory_total: int
    disk_used: int
    disk_total: int
    uptime: int
    storages: list[PveStorageUse]


class PveImage(BaseModel):
    volume: str
    name: str
    storage: str
    size: int
    content: Literal["iso", "import", "vztmpl", "file"]


class PveVolume(BaseModel):
    volume: str
    name: str
    vmid: int | None
    content: str
    format: str
    size: int
    used: int | None


class PveNetwork(BaseModel):
    name: str
    kind: str
    active: bool
    autostart: bool
    cidr: str
    gateway: str
    ports: str
    vlan_aware: bool
    comment: str
    editable: bool


class PveNetworks(BaseModel):
    networks: list[PveNetwork]
    # The changes written on the server and not applied yet, as a diff.
    pending: str


class PveNetworkChange(BaseModel):
    ports: str = Field(default="", max_length=255)
    cidr: str = Field(default="", max_length=64)
    gateway: str = Field(default="", max_length=64)
    vlan_aware: bool = False
    autostart: bool = True
    comment: str = Field(default="", max_length=255)


class PveNetworkCreate(PveNetworkChange):
    name: str = Field(max_length=15)


class PveLogRow(BaseModel):
    time: int | None
    user: str
    target: str
    text: str


class PveTask(BaseModel):
    id: str
    kind: str
    target: str
    user: str
    started: int
    ended: int | None
    status: str
    # From 0 to 1 while it runs, when the server tells.
    progress: float | None


class ImageUpload(BaseModel):
    storage: str
    # A file of this computer.
    path: str = Field(max_length=4096)
    # The SSH key of the server, shown and accepted: files go straight to their storage.
    accepted_key: str | None = None


class ImageDownload(BaseModel):
    storage: str
    url: str = Field(max_length=2048)
    name: str = Field(max_length=255)
    sha256: str = Field(default="", max_length=64)


class NodePowerRequest(BaseModel):
    action: nodes.NodePower


class TerminalKey(BaseModel):
    key: str


def _client(request: Request, server_id: str) -> PveClient:
    client: PveClient = request.app.state.pve_servers.client(server_id)
    return client


def _change(body: PveNetworkChange) -> nodes.NetworkChange:
    return nodes.NetworkChange(**body.model_dump(exclude={"name"}))


@router.get("/nodes/{node}/usage")
def usage(request: Request, server_id: str, node: str) -> PveUsage:
    return PveUsage.model_validate(
        nodes.usage(_client(request, server_id), node), from_attributes=True
    )


@router.get("/nodes/{node}/storages/{storage}")
def volumes(request: Request, server_id: str, node: str, storage: str) -> list[PveVolume]:
    found = nodes.volumes(_client(request, server_id), node, storage)
    return [PveVolume.model_validate(v, from_attributes=True) for v in found]


@router.get("/nodes/{node}/images")
def images(request: Request, server_id: str, node: str) -> list[PveImage]:
    found = nodes.files(_client(request, server_id), node)
    return [PveImage.model_validate(i, from_attributes=True) for i in found]


@router.post("/nodes/{node}/images", status_code=202)
def send_image(
    ctx: Context, request: Request, server_id: str, node: str, body: ImageUpload
) -> TaskInfo:
    """Send a file of this computer to the server: follow /tasks/{id}."""
    servers: Servers = request.app.state.pve_servers
    client, server = servers.client(server_id), servers.server(server_id)
    job = nodes.prepare_file(
        client,
        node,
        body.storage,
        Path(body.path).expanduser(),
        lambda content: transfer.sender(
            servers, server, ctx.backend, client, node, body.accepted_key, content
        ),
    )
    registry: TaskRegistry = request.app.state.tasks
    return task_info(registry.start("pve_image", job))


@router.post("/nodes/{node}/images/url", status_code=202)
def fetch_image(request: Request, server_id: str, node: str, body: ImageDownload) -> TaskInfo:
    """The server downloads an image from the web itself."""
    job = nodes.prepare_image_url(
        _client(request, server_id), node, body.storage, body.url, body.name, body.sha256
    )
    registry: TaskRegistry = request.app.state.tasks
    return task_info(registry.start("pve_image", job))


@router.delete("/nodes/{node}/images", status_code=204)
def delete_image(request: Request, server_id: str, node: str, volume: str) -> Response:
    nodes.delete_file(_client(request, server_id), node, volume)
    return Response(status_code=204)


@router.post("/storages/{storage}/imports", status_code=204)
def accept_imports(request: Request, server_id: str, storage: str) -> Response:
    """Enable the content type Import, which copies to the server go through."""
    nodes.accept_imports(_client(request, server_id), storage)
    return Response(status_code=204)


@router.get("/nodes/{node}/networks")
def networks(request: Request, server_id: str, node: str) -> PveNetworks:
    found, pending = nodes.networks(_client(request, server_id), node)
    return PveNetworks(
        networks=[PveNetwork.model_validate(n, from_attributes=True) for n in found],
        pending=pending,
    )


@router.post("/nodes/{node}/networks", status_code=204)
def create_network(request: Request, server_id: str, node: str, body: PveNetworkCreate) -> Response:
    nodes.create_network(_client(request, server_id), node, body.name, _change(body))
    return Response(status_code=204)


@router.put("/nodes/{node}/networks/{name}", status_code=204)
def update_network(
    request: Request, server_id: str, node: str, name: str, body: PveNetworkChange
) -> Response:
    nodes.update_network(_client(request, server_id), node, name, _change(body))
    return Response(status_code=204)


@router.delete("/nodes/{node}/networks/{name}", status_code=204)
def delete_network(request: Request, server_id: str, node: str, name: str) -> Response:
    nodes.delete_network(_client(request, server_id), node, name)
    return Response(status_code=204)


@router.post("/nodes/{node}/apply-networks", status_code=204)
def apply_networks(request: Request, server_id: str, node: str) -> Response:
    nodes.apply_networks(_client(request, server_id), node)
    return Response(status_code=204)


@router.post("/nodes/{node}/discard-networks", status_code=204)
def discard_networks(request: Request, server_id: str, node: str) -> Response:
    nodes.discard_networks(_client(request, server_id), node)
    return Response(status_code=204)


@router.get("/nodes/{node}/tasks")
def tasks(request: Request, server_id: str, node: str) -> list[PveTask]:
    found = nodes.tasks(_client(request, server_id), node)
    return [PveTask.model_validate(t, from_attributes=True) for t in found]


@router.get("/nodes/{node}/log")
def log(request: Request, server_id: str, node: str) -> list[PveLogRow]:
    rows = nodes.log(_client(request, server_id), node)
    return [PveLogRow.model_validate(r, from_attributes=True) for r in rows]


@router.post("/nodes/{node}/power", status_code=204)
def power(request: Request, server_id: str, node: str, body: NodePowerRequest) -> Response:
    nodes.power(_client(request, server_id), node, body.action)
    return Response(status_code=204)


@router.post("/nodes/{node}/shell")
def shell(request: Request, server_id: str, node: str) -> TerminalKey:
    """A terminal on the server; the key goes to the console WebSocket at once."""
    tickets: remote.ConsoleTickets = request.app.state.pve_tickets
    base = f"/nodes/{remote.check_id(node)}"
    return TerminalKey(key=tickets.open_terminal(_client(request, server_id), server_id, base))
