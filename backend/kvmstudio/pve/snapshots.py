"""Snapshots of a VM, kept by its Proxmox VE server."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..errors import ApiException
from ..services.follow import read_note
from .client import PveClient
from .vms import RemoteVm, path_of

NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{1,39}$")


@dataclass(frozen=True, slots=True)
class RemoteSnapshot:
    name: str
    description: str
    created: int
    memory: bool
    parent: str | None
    # The state the VM started from, last taken or gone back to.
    current: bool
    # Copied from elsewhere without the memory it had: the VM starts when it is gone back to.
    memory_left: bool = False


def check_name(name: str) -> str:
    if not NAME.match(name) or name == "current":
        raise ApiException(422, "pve.bad_snapshot_name", f"invalid snapshot name: {name}")
    return name


def all_of(client: PveClient, vm: RemoteVm) -> list[RemoteSnapshot]:
    rows = client.get(f"{path_of(vm)}/snapshot") or []
    now = next((r.get("parent") for r in rows if r.get("name") == "current"), None)
    return sorted(
        (
            RemoteSnapshot(
                name=str(r["name"]),
                description=text,
                created=int(r.get("snaptime") or 0),
                memory=bool(r.get("vmstate")),
                parent=r.get("parent"),
                current=r["name"] == now,
                memory_left=left,
            )
            for r in rows
            for text, left in [read_note(str(r.get("description", "")).strip())]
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
    left = any(s.name == name and s.memory_left for s in all_of(client, vm))
    return client.post(
        f"{path_of(vm)}/snapshot/{check_name(name)}/rollback", {"start": 1} if left else None
    )


def delete(client: PveClient, vm: RemoteVm, name: str) -> Any:
    return client.delete(f"{path_of(vm)}/snapshot/{check_name(name)}")
