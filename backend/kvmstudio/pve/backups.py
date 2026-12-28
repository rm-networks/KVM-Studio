"""Backups of a Proxmox VE server: those it holds, its jobs, one made now, one restored."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import quote

from ..errors import ApiException
from . import vms as remote
from .client import PveClient

Mode = Literal["snapshot", "suspend", "stop"]
_JOB = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{1,127}")
_SCHEDULE = re.compile(r"[A-Za-z0-9*/,.: -]{1,128}")
_VOLUME = re.compile(r"([A-Za-z][A-Za-z0-9._-]*):(backup/[A-Za-z0-9._:+/-]+)")
# What tells when a job runs, not what it does.
_WHEN = ("id", "type", "enabled", "schedule", "next-run", "starttime", "dow", "comment", "digest",
         "repeat-missed", "node")  # fmt: skip


@dataclass(frozen=True, slots=True)
class Backup:
    volume: str
    storage: str
    vmid: int | None
    # A container is only restored in the page of the server.
    vm: bool
    created: int
    size: int
    notes: str
    protected: bool


@dataclass(frozen=True, slots=True)
class Job:
    id: str
    enabled: bool
    schedule: str
    next: int | None
    storage: str
    mode: str
    # None: every VM.
    vmids: list[int] | None
    pool: str
    comment: str


@dataclass(frozen=True, slots=True)
class NewJob:
    schedule: str
    storage: str
    mode: Mode
    vmids: list[int] | None
    # How many backups of each VM stay; None: as the storage says.
    keep: int | None
    comment: str = ""


def _bad(value: str) -> ApiException:
    return ApiException(400, "pve.bad_id", value)


def storages(client: PveClient, node: str) -> list[str]:
    return [s.name for s in remote.storages(client, node) if "backup" in s.content]


def held(client: PveClient, node: str) -> list[Backup]:
    """The backups of every storage of the node, the latest first."""
    found = []
    for storage in storages(client, node):
        path = f"/nodes/{remote.check_id(node)}/storage/{remote.check_id(storage)}/content"
        for row in client.get(path, content="backup") or []:
            name = str(row["volid"])
            found.append(
                Backup(
                    volume=name,
                    storage=storage,
                    vmid=int(row["vmid"]) if row.get("vmid") else None,
                    vm=row.get("subtype") == "qemu" or "vzdump-qemu-" in name or "/vm/" in name,
                    created=int(row.get("ctime") or 0),
                    size=int(row.get("size") or 0),
                    notes=str(row.get("notes") or ""),
                    protected=bool(row.get("protected")),
                )
            )
    # A storage shared by several entries shows the same backup in each.
    return sorted(found, key=lambda b: (-b.created, b.volume))


def make(client: PveClient, vm: remote.RemoteVm, storage: str, mode: Mode, notes: str) -> str:
    form: dict[str, Any] = {
        "vmid": vm.vmid,
        "storage": remote.check_id(storage),
        "mode": mode,
        "compress": "zstd",
    }
    if notes:
        # A template: what is between two braces would be replaced.
        notes = notes.replace("{{", "{ {").replace("}}", "} }")
        form["notes-template"] = notes.replace("\\", "\\\\").replace("\n", "\\n")
    return str(client.post(f"/nodes/{vm.node}/vzdump", form))


def _volume(volume: str) -> tuple[str, str]:
    found = _VOLUME.fullmatch(volume)
    if found is None or ".." in volume:
        raise _bad(volume)
    return found[1], found[2]


def restore(
    client: PveClient, node: str, volume: str, *, storage: str | None, over: int | None
) -> tuple[int, str]:
    """As a new VM, or over one that is off; its number and the task."""
    _volume(volume)
    form: dict[str, Any] = {"archive": volume}
    if storage:
        form["storage"] = remote.check_id(storage)
    if over is None:
        vmid = int(client.get("/cluster/nextid"))
        # Other addresses for its network cards: the first VM may still be there.
        form["unique"] = 1
    else:
        vm = remote.find(client, over)
        if vm.state != "shutoff":
            raise ApiException(409, "vm.not_shut_off", "Shut the VM down first")
        vmid, node = over, vm.node
        form["force"] = 1
    form["vmid"] = vmid
    return vmid, str(client.post(f"/nodes/{remote.check_id(node)}/qemu", form))


def delete(client: PveClient, node: str, volume: str) -> None:
    storage, _ = _volume(volume)
    path = f"/nodes/{remote.check_id(node)}/storage/{storage}/content/{quote(volume, safe='')}"
    client.wait(client.delete(path))


# Jobs


def jobs(client: PveClient) -> list[Job]:
    found = []
    for row in client.get("/cluster/backup") or []:
        listed = str(row.get("vmid") or "")
        found.append(
            Job(
                id=str(row["id"]),
                enabled=bool(int(row.get("enabled", 1))),
                schedule=str(row.get("schedule") or row.get("starttime") or ""),
                next=int(row["next-run"]) if row.get("next-run") else None,
                storage=str(row.get("storage") or ""),
                mode=str(row.get("mode") or "snapshot"),
                vmids=None
                if row.get("all")
                else [int(v) for v in listed.split(",") if v.strip().isdigit()],
                pool=str(row.get("pool") or ""),
                comment=str(row.get("comment") or ""),
            )
        )
    return sorted(found, key=lambda j: j.id)


def _checked(job: str) -> str:
    if not _JOB.fullmatch(job):
        raise _bad(job)
    return job


def create_job(client: PveClient, new: NewJob) -> None:
    if not _SCHEDULE.fullmatch(new.schedule):
        raise _bad(new.schedule)
    form: dict[str, Any] = {
        "schedule": new.schedule,
        "storage": remote.check_id(new.storage),
        "mode": new.mode,
        "compress": "zstd",
        "enabled": 1,
    }
    if new.vmids is None:
        form["all"] = 1
    else:
        form["vmid"] = ",".join(str(int(v)) for v in new.vmids)
    if new.keep is not None:
        form["prune-backups"] = f"keep-last={new.keep}"
    if new.comment:
        form["comment"] = new.comment
    client.post("/cluster/backup", form)


def enable_job(client: PveClient, job: str, enabled: bool) -> None:
    client.put(f"/cluster/backup/{_checked(job)}", {"enabled": int(enabled)})


def delete_job(client: PveClient, job: str) -> None:
    client.delete(f"/cluster/backup/{_checked(job)}")


def run_job(client: PveClient, job: str) -> list[str]:
    """Now, on each node it is for: the tasks it starts."""
    row = client.get(f"/cluster/backup/{_checked(job)}")
    form = {k: v for k, v in row.items() if k not in _WHEN}
    pruned = form.get("prune-backups")
    if isinstance(pruned, dict):
        form["prune-backups"] = ",".join(f"{k}={v}" for k, v in pruned.items())
    online = [n["node"] for n in client.get("/nodes") if n.get("status") == "online"]
    chosen = [n for n in online if not row.get("node") or n == row["node"]]
    if not form.get("all") and not form.get("pool"):
        # A node refuses a VM it does not hold.
        where = {v.vmid: v.node for v in remote.list_vms(client)}
        wanted = [int(v) for v in str(form.get("vmid") or "").split(",") if v.strip().isdigit()]
        started = []
        for node in chosen:
            there = [str(v) for v in wanted if where.get(v) == node]
            if there:
                wanted_there = {**form, "vmid": ",".join(there)}
                started.append(client.post(f"/nodes/{node}/vzdump", wanted_there))
        return [str(upid) for upid in started]
    return [str(client.post(f"/nodes/{node}/vzdump", form)) for node in chosen]
