"""Pools, users and permissions of a Proxmox VE server (owner only)."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from ..pve import access
from ..pve.client import PveClient
from ..services import activity

router = APIRouter(prefix="/pve/servers/{server_id}/access", tags=["pve"])


class PvePool(BaseModel):
    id: str = Field(max_length=128)
    comment: str = Field(default="", max_length=255)


class PvePoolMember(BaseModel):
    vmid: int
    name: str
    # Empty: in none.
    pool: str


class PveUser(BaseModel):
    id: str
    enabled: bool
    comment: str


class PvePermission(BaseModel):
    path: str = Field(max_length=255)
    kind: access.Kind
    who: str = Field(max_length=128)
    role: str = Field(max_length=64)
    propagate: bool = True


class PveAccess(BaseModel):
    pools: list[PvePool]
    members: list[PvePoolMember]
    users: list[PveUser]
    roles: list[str]
    permissions: list[PvePermission]


class PveMembership(BaseModel):
    pool: str = Field(max_length=128)
    vmid: int = Field(ge=1)
    member: bool


class PveNewUser(BaseModel):
    # Without the realm: the server's own.
    name: str = Field(max_length=58)
    password: str = Field(min_length=8, max_length=64)
    comment: str = Field(default="", max_length=255)


class PveUserChange(BaseModel):
    enabled: bool


class PvePermissionChange(PvePermission):
    given: bool


def _client(request: Request, server_id: str) -> PveClient:
    client: PveClient = request.app.state.pve_servers.client(server_id)
    return client


@router.get("")
def read(request: Request, server_id: str) -> PveAccess:
    return PveAccess.model_validate(access.read(_client(request, server_id)), from_attributes=True)


@router.post("/pools", status_code=204)
def create_pool(request: Request, server_id: str, body: PvePool) -> Response:
    activity.about(body.id)
    access.create_pool(_client(request, server_id), body.id, body.comment)
    return Response(status_code=204)


@router.put("/pools", status_code=204)
def set_member(request: Request, server_id: str, body: PveMembership) -> Response:
    activity.about(f"{body.pool}: {body.vmid}")
    access.set_member(_client(request, server_id), body.pool, body.vmid, body.member)
    return Response(status_code=204)


@router.delete("/pools", status_code=204)
def delete_pool(request: Request, server_id: str, pool: str) -> Response:
    activity.about(pool)
    access.delete_pool(_client(request, server_id), pool)
    return Response(status_code=204)


@router.post("/users", status_code=204)
def create_user(request: Request, server_id: str, body: PveNewUser) -> Response:
    activity.about(body.name)
    access.create_user(_client(request, server_id), body.name, body.password, body.comment)
    return Response(status_code=204)


@router.put("/users/{user}", status_code=204)
def change_user(request: Request, server_id: str, user: str, body: PveUserChange) -> Response:
    activity.about(user)
    access.enable_user(_client(request, server_id), user, body.enabled)
    return Response(status_code=204)


@router.delete("/users/{user}", status_code=204)
def delete_user(request: Request, server_id: str, user: str) -> Response:
    activity.about(user)
    access.delete_user(_client(request, server_id), user)
    return Response(status_code=204)


@router.put("/permissions", status_code=204)
def set_permission(request: Request, server_id: str, body: PvePermissionChange) -> Response:
    activity.about(f"{body.who} {body.path} {body.role}")
    wanted = access.Permission(body.path, body.kind, body.who, body.role, body.propagate)
    access.set_permission(_client(request, server_id), wanted, body.given)
    return Response(status_code=204)
