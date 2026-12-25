"""Other KVM Studio driven from this one. The owner only: they are the owner's connections."""

from __future__ import annotations

import re

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ..auth.accounts import MAX_PASSWORD
from ..context import Context
from ..errors import ApiException
from ..peers import transfer
from ..peers.peers import DEFAULT_PORT, Peer, Peers
from ..services import activity
from ..services.copies import from_computer, to_computer
from ..services.unfinished import Leftovers
from . import copies, keyring
from .clone import TaskInfo
from .pve import ServerName
from .vms import VmName

router = APIRouter(prefix="/peers", tags=["peers"])

# What our interface asks of a peer for its VMs. The peer refuses the rest to
# a guest anyway; its own connections and sessions are none of our business.
RELAYED = re.compile(
    r"^(vms|isos|networks|host|host/summary|library|library/folders|library/order|profiles|profiles/guess|"
    r"vms/[^/]+(/.*)?|library/folders/[a-z-]+|tasks/[^/]+(/cancel)?)$"
)


class PeerInfo(BaseModel):
    id: str
    host: str
    port: int
    user: str
    # How the person calls it; empty: by its address.
    name: str = ""
    connected: bool
    # Its password is in the keyring of the system.
    saved: bool = False


class PeerConnect(BaseModel):
    host: str = Field(max_length=255)
    port: int = Field(default=DEFAULT_PORT, ge=1, le=65535)
    # The account there; empty: "guest".
    user: str = Field(default="", max_length=64)
    # Empty: the one the keyring holds for this KVM Studio.
    password: str = Field(default="", max_length=MAX_PASSWORD)
    # Keep it in the keyring of the system, or no longer; None: as it was.
    remember: bool | None = None
    # The certificate the user was shown and agreed to.
    accepted_fingerprint: str | None = None


def _peers(request: Request) -> Peers:
    peers: Peers = request.app.state.peers
    return peers


def _info(peers: Peers, peer: Peer) -> PeerInfo:
    return PeerInfo(
        id=peer.id,
        host=peer.host,
        port=peer.port,
        user=peer.user,
        name=peer.name,
        connected=peers.connected(peer.id),
        saved=peer.saved,
    )


@router.get("")
def known(request: Request) -> list[PeerInfo]:
    peers = _peers(request)
    return [_info(peers, p) for p in peers.all()]


@router.post("", status_code=201)
def connect(request: Request, body: PeerConnect) -> PeerInfo:
    peers = _peers(request)
    activity.about(body.host)

    def connect(password: str) -> Peer:
        return peers.connect(
            body.host, body.port, password, body.accepted_fingerprint, user=body.user
        )

    known = peers.known(body.host, body.port)
    return _info(
        peers, keyring.sign_in(known, body.password, body.remember, connect, peers.mark_saved)
    )


@router.post("/{peer_id}/disconnect", status_code=204)
def disconnect(request: Request, peer_id: str) -> Response:
    _peers(request).disconnect(peer_id)
    return Response(status_code=204)


@router.patch("/{peer_id}", status_code=204)
def rename(request: Request, peer_id: str, body: ServerName) -> Response:
    _peers(request).rename(peer_id, body.name)
    return Response(status_code=204)


@router.delete("/{peer_id}", status_code=204)
def forget(request: Request, peer_id: str) -> Response:
    peers = _peers(request)
    for peer in peers.all():
        if peer.id == peer_id:
            keyring.forget(peer)
    peers.forget(peer_id)
    return Response(status_code=204)


class PeerDownload(BaseModel):
    # The VM, by its id on the peer.
    uuid: str = Field(max_length=64)
    name: VmName
    folder: str = Field(default="", max_length=1024)
    network: str | None = Field(default=None, max_length=64)


@router.post("/{peer_id}/download", status_code=202)
def download(ctx: Context, request: Request, peer_id: str, body: PeerDownload) -> TaskInfo:
    """Copy a VM of the peer to this computer: follow /tasks/{id}."""
    activity.about(body.name)

    def build(cut: Leftovers | None) -> copies.Job:
        client = _peers(request).client(peer_id)
        source, close = transfer.from_peer(client, ctx.backend, body.uuid)
        try:
            job = to_computer(
                source,
                ctx.backend,
                ctx.config,
                name=body.name,
                folder=body.folder,
                network=body.network,
                cut=cut,
            )
        except BaseException:
            close()
            raise
        return transfer.closing(job, close)

    return copies.start(request, "peer_download", body, body.name, build)


@router.post("/{peer_id}/upload", status_code=202)
def upload(ctx: Context, request: Request, peer_id: str, body: PeerDownload) -> TaskInfo:
    """Copy a VM of this computer to the peer, in a folder and on a network of the peer."""
    activity.about(body.name)

    def build(cut: Leftovers | None) -> copies.Job:
        return transfer.to_peer(
            from_computer(ctx.backend, body.uuid),
            _peers(request).client(peer_id),
            ctx.config,
            name=body.name,
            folder=body.folder,
            network=body.network,
            cut=cut,
        )

    return copies.start(request, "peer_upload", body, body.name, build, vm=body.uuid)


async def relay(request: Request, peer_id: str, path: str) -> Response:
    """The same call on the peer, answered as it answers."""
    # The path as it came: decoding it would let %2F change what is asked.
    raw = request.scope.get("raw_path", b"").decode("ascii", "replace").partition("?")[0]
    asked = raw.partition(f"/peers/{peer_id}/api/")[2]
    if not RELAYED.fullmatch(path) or not RELAYED.fullmatch(asked) or ".." in path.split("/"):
        raise ApiException(404, "peer.not_relayed", path)
    query = f"?{request.url.query}" if request.url.query else ""
    body = await request.body()
    client = _peers(request).client(peer_id)
    status, answer = await run_in_threadpool(
        client.request, request.method, f"/api/{asked}{query}", body or None
    )
    if status == 204:
        return Response(status_code=204)
    return Response(answer, status_code=status, media_type="application/json")


router.add_api_route(
    "/{peer_id}/api/{path:path}",
    relay,
    methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    include_in_schema=False,
)
