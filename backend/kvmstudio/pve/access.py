"""Who may do what on a Proxmox VE server: pools, users, permissions."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

from ..errors import ApiException
from .client import PveClient

ROOT = "root@pam"
# The realm whose users and passwords the server keeps itself.
REALM = "pve"
_POOL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*){0,2}")
_USER = re.compile(r"[^\s:/@]{1,58}@[A-Za-z][A-Za-z0-9._-]{0,31}")
_WHO = re.compile(r"[^\s/]{1,128}")
_ROLE = re.compile(r"[A-Za-z0-9._-]{1,64}")
_PATH = re.compile(r"/|(/[A-Za-z0-9._-]+)+")

Kind = Literal["user", "group", "token"]


@dataclass(frozen=True)
class Member:
    vmid: int
    name: str
    pool: str


@dataclass(frozen=True)
class Pool:
    id: str
    comment: str


@dataclass(frozen=True)
class User:
    id: str
    enabled: bool
    comment: str


@dataclass(frozen=True)
class Permission:
    path: str
    kind: Kind
    who: str
    role: str
    # Given to everything under path too.
    propagate: bool


@dataclass(frozen=True)
class Access:
    pools: list[Pool]
    members: list[Member]
    users: list[User]
    roles: list[str]
    permissions: list[Permission]


def _checked(pattern: re.Pattern[str], value: str) -> str:
    if not pattern.fullmatch(value):
        raise ApiException(400, "pve.bad_id", value)
    return value


def read(client: PveClient) -> Access:
    pools = [Pool(str(p["poolid"]), str(p.get("comment") or "")) for p in client.get("/pools")]
    members = [
        Member(int(v["vmid"]), str(v.get("name") or v["vmid"]), str(v.get("pool") or ""))
        for v in client.get("/cluster/resources", type="vm")
    ]
    users = [
        User(str(u["userid"]), bool(int(u.get("enable", 1))), str(u.get("comment") or ""))
        for u in client.get("/access/users")
    ]
    permissions = [
        Permission(
            str(a["path"]), a["type"], str(a["ugid"]), str(a["roleid"]), bool(a.get("propagate"))
        )
        for a in client.get("/access/acl")
    ]
    return Access(
        pools=sorted(pools, key=lambda p: p.id),
        members=sorted(members, key=lambda m: m.vmid),
        users=sorted(users, key=lambda u: u.id),
        roles=sorted(str(r["roleid"]) for r in client.get("/access/roles")),
        permissions=sorted(permissions, key=lambda a: (a.path, a.who, a.role)),
    )


def create_pool(client: PveClient, pool: str, comment: str) -> None:
    client.post("/pools", {"poolid": _checked(_POOL, pool), "comment": comment})


def delete_pool(client: PveClient, pool: str) -> None:
    """The server refuses while something is in it."""
    client.delete("/pools", poolid=_checked(_POOL, pool))


def set_member(client: PveClient, pool: str, vmid: int, member: bool) -> None:
    form: dict[str, Any] = {"poolid": _checked(_POOL, pool), "vms": vmid}
    # A VM is in one pool at most: it leaves the one it was in.
    form["allow-move" if member else "delete"] = 1
    client.put("/pools", form)


def create_user(client: PveClient, name: str, password: str, comment: str) -> str:
    user = _checked(_USER, f"{name}@{REALM}")
    client.post("/access/users", {"userid": user, "password": password, "comment": comment})
    return user


def _other(client: PveClient, user: str) -> str:
    """A user who may be changed: neither root nor the one signed in, who would lock us out."""
    if user in (ROOT, client.username.partition("!")[0]):
        raise ApiException(409, "pve.own_user", user)
    return _checked(_USER, user)


def enable_user(client: PveClient, user: str, enabled: bool) -> None:
    client.put(f"/access/users/{_other(client, user)}", {"enable": int(enabled)})


def delete_user(client: PveClient, user: str) -> None:
    client.delete(f"/access/users/{_other(client, user)}")


def set_permission(client: PveClient, permission: Permission, given: bool) -> None:
    form: dict[str, Any] = {
        "path": _checked(_PATH, permission.path),
        "roles": _checked(_ROLE, permission.role),
        f"{permission.kind}s": _checked(_WHO, permission.who),
        "propagate": int(permission.propagate),
    }
    if not given:
        form["delete"] = 1
    client.put("/access/acl", form)
