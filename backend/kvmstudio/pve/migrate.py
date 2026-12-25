"""A VM of a Proxmox VE cluster goes to another of its nodes, without stopping if it runs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..errors import ApiException
from .client import PveClient
from .vms import RemoteVm, Storage, check_id, path_of, storages


@dataclass(frozen=True, slots=True)
class Target:
    node: str
    # Those that take the disks of a VM.
    storages: list[Storage]
    # The storages of the VM this node does not have: its disks need another one.
    missing: list[str]


@dataclass(frozen=True, slots=True)
class Migration:
    targets: list[Target]
    # Bytes that are on this node alone, and are copied with the VM.
    local_size: int
    # What cannot leave this node: devices of the host, images in a local storage.
    held_by: list[str]


def plan(client: PveClient, vm: RemoteVm) -> Migration:
    """Where a VM can go, and what comes with it, as the server says."""
    found: dict[str, Any] = client.get(f"{path_of(vm)}/migrate") or {}
    refused: dict[str, Any] = found.get("not_allowed_nodes") or {}
    disks = [d for d in found.get("local_disks") or [] if not d.get("cdrom")]
    images = [str(d["volid"]) for d in found.get("local_disks") or [] if d.get("cdrom")]
    names = sorted(
        str(n["node"])
        for n in client.get("/nodes") or []
        if n.get("status") == "online" and n["node"] != vm.node
    )
    targets = [
        Target(
            node=name,
            storages=[s for s in storages(client, name) if "images" in s.content],
            missing=[str(s) for s in (refused.get(name) or {}).get("unavailable_storages") or []],
        )
        for name in names
    ]
    held = [str(r) for r in found.get("local_resources") or []]
    return Migration(targets, sum(int(d.get("size") or 0) for d in disks), held + images)


def start(client: PveClient, vm: RemoteVm, node: str, storage: str | None) -> Any:
    """storage: where its disks go on that node; None: in storages of the same name."""
    if vm.node == node:
        raise ApiException(409, "pve.same_node", f"{vm.name} is already on {node}")
    form: dict[str, Any] = {"target": check_id(node), "with-local-disks": 1}
    if vm.state not in ("shutoff", "suspended"):
        form["online"] = 1
    if storage:
        form["targetstorage"] = check_id(storage)
    return client.post(f"{path_of(vm)}/migrate", form)
