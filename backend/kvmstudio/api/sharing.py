"""LAN sharing (F-100 to F-106), owner only: state, accounts and who is logged in."""

from __future__ import annotations

import time
from typing import Annotated

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ..auth import accounts
from ..context import Context
from ..errors import ApiException
from ..services import activity

router = APIRouter(prefix="/sharing", tags=["sharing"])
UUID = r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$"


class SharingState(BaseModel):
    # In the configuration (applied at start).
    enabled: bool
    # Listening on the LAN right now.
    active: bool
    # Why it is not, though it was asked for.
    problem: str | None
    https_port: int
    accounts: list[SharingAccount]
    addresses: list[str]
    fingerprint: str
    guests: int
    # The firewall the helper opened the port in, if any.
    firewall: str | None


class GuestSession(BaseModel):
    id: str
    account: str
    address: str
    # Unix times of the login and of the last request.
    since: float
    last_seen: float


class SharingAccount(BaseModel):
    name: str
    role: accounts.AccountRole
    vms: list[str] | None


class AccountChange(BaseModel):
    role: accounts.AccountRole
    # The only VMs it reaches; null for all. Left out: the account keeps what it has.
    vms: list[Annotated[str, Field(pattern=UUID)]] | None = Field(default=None, max_length=1000)
    # None: the account keeps the one it has.
    password: str | None = Field(
        default=None, min_length=accounts.MIN_PASSWORD, max_length=accounts.MAX_PASSWORD
    )


@router.get("")
async def state(ctx: Context) -> SharingState:
    sharing = ctx.sharing
    return SharingState(
        enabled=ctx.config.web.share_on_lan,
        active=sharing is not None,
        problem=ctx.sharing_problem,
        https_port=ctx.config.web.https_port,
        accounts=[
            SharingAccount(name=a.name, role=a.role, vms=a.vms)
            for a in await run_in_threadpool(accounts.all_accounts)
        ],
        addresses=await run_in_threadpool(ctx.backend.platform.host_addresses),
        fingerprint=sharing.fingerprint if sharing else "",
        guests=sharing.sessions.count() if sharing else 0,
        firewall=sharing.firewall if sharing else None,
    )


@router.get("/sessions")
async def sessions(ctx: Context) -> list[GuestSession]:
    """Who is logged in, the latest login first."""
    now, found = time.time(), ctx.sharing.sessions.all() if ctx.sharing else []
    return [
        GuestSession(
            id=s.ref,
            account=s.account,
            address=s.address,
            since=now - s.age,
            last_seen=now - s.idle,
        )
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


def _log_out(ctx: Context, name: str) -> None:
    if ctx.sharing is not None:
        ctx.sharing.sessions.close_account(name)


@router.put("/accounts/{name}", status_code=204)
async def put_account(ctx: Context, name: str, body: AccountChange) -> Response:
    """Make an account, or change its password or what it may do."""
    if not accounts.NAME_RE.match(name):
        raise ApiException(422, "sharing.bad_name", f"invalid name: {name}")
    if body.password is not None and body.password.strip() != body.password:
        raise ApiException(422, "sharing.bad_password", "No spaces around the password")
    known = await run_in_threadpool(accounts.all_accounts)
    if len(known) >= accounts.MAX_ACCOUNTS and all(a.name != name for a in known):
        raise ApiException(409, "sharing.too_many", f"At most {accounts.MAX_ACCOUNTS} accounts")
    vms = body.vms
    if "vms" not in body.model_fields_set:
        vms = next((a.vms for a in known if a.name == name), None)
    try:
        await run_in_threadpool(accounts.put, name, body.role, body.password, vms)
    except KeyError:
        raise ApiException(422, "sharing.no_password", "A new account needs a password") from None
    # Whoever is logged in with it logs in again: other password, other rights.
    _log_out(ctx, name)
    return Response(status_code=204)


@router.delete("/accounts/{name}", status_code=204)
async def delete_account(ctx: Context, name: str) -> Response:
    if not await run_in_threadpool(accounts.remove, name):
        raise ApiException(404, "sharing.no_account", f"no account {name}")
    _log_out(ctx, name)
    return Response(status_code=204)
