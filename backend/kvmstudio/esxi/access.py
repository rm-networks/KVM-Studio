"""Who may do what on an ESXi server: its own users, and their permissions."""

from __future__ import annotations

import re

from ..errors import ApiException
from ..pve.access import Access, Member, Permission, User
from . import vms
from .client import EsxiClient, Ref, el, ref, text

EVERYTHING = "/"
_ACCOUNTS: Ref = ("HostLocalAccountManager", "ha-localacctmgr")
_RIGHTS: Ref = ("AuthorizationManager", "ha-authmgr")
_DIRECTORY: Ref = ("UserDirectory", "ha-user-directory")
_ROOT: Ref = ("Folder", "ha-folder-root")
# The server needs them.
_OWN = ("root", "dcui", "vpxuser")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9._-]{0,30}")
# DOMAIN\\name, or name@domain.
_DOMAIN_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._@\\-]{0,100}")
_VM = re.compile(r"/vms/(\d{1,9})")
# Roles nobody gives: the server's own.
_HIDDEN = ("Anonymous", "View")


def _roles(client: EsxiClient) -> dict[int, str]:
    rows = client.value(_RIGHTS, "roleList")
    return {int(text(r, "roleId")): text(r, "name") for r in rows}


def _entity(path: str) -> Ref:
    if path == EVERYTHING:
        return _ROOT
    found = _VM.fullmatch(path)
    if found is None:
        raise ApiException(400, "pve.bad_id", path)
    return ("VirtualMachine", found[1])


def _path(entity: str) -> str | None:
    return EVERYTHING if entity == _ROOT[1] else f"/vms/{entity}" if entity.isdigit() else None


def read(client: EsxiClient) -> Access:
    roles = _roles(client)
    users = client.call(
        "RetrieveUserGroups",
        _DIRECTORY,
        el("searchStr", ""),
        el("exactMatch", False),
        el("findUsers", True),
        el("findGroups", False),
    )
    permissions = []
    for row in client.call("RetrieveAllPermissions", _RIGHTS):
        path, role = _path(text(row, "entity")), roles.get(int(text(row, "roleId", "0")))
        if path and role and text(row, "group") != "true":
            through = text(row, "propagate") == "true"
            permissions.append(Permission(path, "user", text(row, "principal"), role, through))
    return Access(
        pools=[],
        members=[Member(vm.vmid, vm.name, "") for vm in vms.list_vms(client)],
        users=sorted(
            (User(text(u, "principal"), True, text(u, "fullName")) for u in users),
            key=lambda u: u.id,
        ),
        roles=sorted(r for r in roles.values() if r not in _HIDDEN),
        permissions=sorted(permissions, key=lambda p: (p.path, p.who, p.role)),
    )


def _other(client: EsxiClient, user: str) -> str:
    """Neither an account of the server nor the one signed in, who would lock us out."""
    if user in (*_OWN, client.username):
        raise ApiException(409, "pve.own_user", user)
    if not (_DOMAIN_NAME if client.vcenter else _NAME).fullmatch(user):
        raise ApiException(400, "pve.bad_id", user)
    return user


def create_user(client: EsxiClient, name: str, password: str, comment: str) -> None:
    client.call(
        "CreateUser",
        _ACCOUNTS,
        el(
            "user",
            el("id", _other(client, name)),
            el("password", password),
            el("description", comment),
        ),
    )


def delete_user(client: EsxiClient, user: str) -> None:
    client.call("RemoveUser", _ACCOUNTS, el("userName", _other(client, user)))


def set_permission(client: EsxiClient, permission: Permission, given: bool) -> None:
    who, entity = _other(client, permission.who), _entity(permission.path)
    if not given:
        client.call(
            "RemoveEntityPermission",
            _RIGHTS,
            ref("entity", entity),
            el("user", who),
            el("isGroup", False),
        )
        return
    role = next((key for key, name in _roles(client).items() if name == permission.role), None)
    if role is None:
        raise ApiException(400, "pve.bad_id", permission.role)
    client.call(
        "SetEntityPermissions",
        _RIGHTS,
        ref("entity", entity),
        el(
            "permission",
            el("principal", who),
            el("group", False),
            el("roleId", role),
            el("propagate", permission.propagate),
        ),
    )
