"""Snapshots of a VM, kept by its Proxmox VE server."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..errors import ApiException
from .client import PveClient
from .vms import RemoteVm, path_of

_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{1,39}$")


@dataclass(frozen=True, slots=True)
class RemoteSnapshot:
    name: str
    description: str
    created: int
    memory: bool
    parent: str | None
    # The state the VM started from, last taken or gone back to.
    current: bool


def check_name(name: str) -> str:
    if not _NAME_RE.match(name) or name == "current":
        raise ApiException(422, "pve.bad_snapshot_name", f"invalid snapshot name: {name}")
    return name


def all_of(client: PveClient, vm: RemoteVm) -> list[RemoteSnapshot]:
    rows = client.get(f"{path_of(vm)}/snapshot") or []
    now = next((r.get("parent") for r in rows if r.get("name") == "current"), None)
    return sorted(
        (
            RemoteSnapshot(
                name=str(r["name"]),
                description=str(r.get("description", "")).strip(),
                created=int(r.get("snaptime") or 0),
                memory=bool(r.get("vmstate")),
                parent=r.get("parent"),
                current=r["name"] == now,
            )
            for r in rows
            if r.get("name") != "current"
        ),
        key=lambda s: (s.created, s.name),
    )


def take(client: PveClient, vm: RemoteVm, name: str, description: str, *, memory: bool) -> Any:
    form: dict[str, Any] = {"snapname": check_name(name), "description": description or None}
    if memory and not vm.container:
        form["vmstate"] = 1
    return client.post(f"{path_of(vm)}/snapshot", form)


def revert(client: PveClient, vm: RemoteVm, name: str) -> Any:
    return client.post(f"{path_of(vm)}/snapshot/{check_name(name)}/rollback")


def delete(client: PveClient, vm: RemoteVm, name: str) -> Any:
    return client.delete(f"{path_of(vm)}/snapshot/{check_name(name)}")
