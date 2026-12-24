"""LAN sharing (F-100 to F-106), owner only: state and the guest password."""

from __future__ import annotations

import time

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ..auth import guest
from ..context import Context
from ..errors import ApiException
from ..services import activity

router = APIRouter(prefix="/sharing", tags=["sharing"])


class SharingState(BaseModel):
    # In the configuration (applied at start).
    enabled: bool
    # Listening on the LAN right now.
    active: bool
    # Why it is not, though it was asked for.
    problem: str | None
    https_port: int
    has_password: bool
    addresses: list[str]
    fingerprint: str
    guests: int
    # The firewall the helper opened the port in, if any.
    firewall: str | None


class GuestSession(BaseModel):
    id: str
    address: str
    # Unix times of the login and of the last request.
    since: float
    last_seen: float


class GuestPassword(BaseModel):
    password: str = Field(min_length=guest.MIN_PASSWORD, max_length=guest.MAX_PASSWORD)


@router.get("")
async def state(ctx: Context) -> SharingState:
    sharing = ctx.sharing
    return SharingState(
        enabled=ctx.config.web.share_on_lan,
        active=sharing is not None,
        problem=ctx.sharing_problem,
        https_port=ctx.config.web.https_port,
        has_password=await run_in_threadpool(guest.has_password),
        addresses=await run_in_threadpool(ctx.backend.platform.host_addresses),
        fingerprint=sharing.fingerprint if sharing else "",
        guests=sharing.sessions.count() if sharing else 0,
        firewall=sharing.firewall if sharing else None,
    )


@router.get("/sessions")
async def sessions(ctx: Context) -> list[GuestSession]:
    """Who is logged in with the guest account, the latest login first."""
    now, found = time.time(), ctx.sharing.sessions.all() if ctx.sharing else []
    return [
        GuestSession(id=s.ref, address=s.address, since=now - s.age, last_seen=now - s.idle)
        for s in sorted(found, key=lambda s: s.age)
    ]


@router.delete("/sessions/{ref}", status_code=204)
async def close_session(ctx: Context, ref: str) -> Response:
    """Log one guest out: its consoles close too."""
    address = ctx.sharing.sessions.close_ref(ref) if ctx.sharing else None
    if address is None:
        raise ApiException(404, "sharing.no_session", "This session is already over")
    activity.about(address)
    return Response(status_code=204)


@router.put("/password", status_code=204)
async def set_password(ctx: Context, body: GuestPassword) -> Response:
    if body.password.strip() != body.password or not body.password:
        raise ApiException(422, "sharing.bad_password", "No spaces around the password")
    await run_in_threadpool(guest.set_password, body.password)
    # Guests logged in with the old password have to log in again.
    if ctx.sharing is not None:
        ctx.sharing.sessions.close_all()
    return Response(status_code=204)
