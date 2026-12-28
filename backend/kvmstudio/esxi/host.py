"""An ESXi server itself: how busy it is, its datastores, images and networks."""

from __future__ import annotations

import contextlib
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ..errors import ApiException
from ..pve.node import Image, LogRow, NodePower, NodeUse, StorageUse, TaskRow, Volume
from ..pve.upload import stored_name
from ..pve.vms import MIB, NodeResources, Storage
from ..services.tasks import Task
from . import files
from .client import HOST, EsxiClient, Ref, el, number, text
from .devices import check_iso

EVENTS = ("EventManager", "ha-eventmgr")
TASKS = ("TaskManager", "ha-taskmgr")
LATEST_EVENTS = 300
# The server talks to itself under this name every few minutes.
_ITSELF = "vpxuser"
NETWORKS = ("HostNetworkSystem", "networkSystem")
# Where files sent from this computer go.
IMAGE_FOLDER = "ISO"
_SENT_RE = re.compile(
    rf"^\[[^\[\]/\x00-\x1f]{{1,80}}\] {IMAGE_FOLDER}/[A-Za-z0-9_-][A-Za-z0-9_.-]{{0,250}}$"
)
_NET_RE = re.compile(r"^[^\x00-\x1f/\\%]{1,47}$")


# What a file of a VM is; the small ones are left out.
_KINDS = {"diskExtent": "images", "snapshotData": "snapshot", "snapshotMemory": "snapshot",
          "suspendMemory": "swap", "swap": "swap", "uwswap": "swap"}  # fmt: skip
_SHOWN = 1024 * 1024


@dataclass(frozen=True, slots=True)
class PortGroup:
    """A network of the server: where the cards of VMs are plugged."""

    name: str
    switch: str
    vlan: int
    # Physical cards the switch goes out through; none: the VMs are among themselves.
    uplinks: list[str]
    # Carries the server's own address: never changed from here.
    management: bool


def datastore_refs(client: EsxiClient, *, fresh: bool = False) -> list[tuple[Ref, StorageUse]]:
    """fresh: with the space left now. The server keeps an old figure until it is asked."""
    if fresh:
        for key in client.read(HOST, "name", through="datastore", of="Datastore"):
            with contextlib.suppress(ApiException):  # an account that only reads may not
                client.call("RefreshDatastore", ("Datastore", key))
    found = client.read(HOST, "summary", through="datastore", of="Datastore")
    rows = []
    for key, props in found.items():
        summary = props.get("summary")
        if summary is None or text(summary, "accessible") != "true":
            continue
        total = number(summary, "capacity")
        rows.append(
            (
                ("Datastore", key),
                StorageUse(
                    name=text(summary, "name"),
                    type=text(summary, "type"),
                    content=["images", "iso"],
                    used=total - number(summary, "freeSpace"),
                    total=total,
                    shared=text(summary, "multipleHostAccess") == "true",
                ),
            )
        )
    return sorted(rows, key=lambda row: (row[1].name.lower(), row[1].name))


def datastores(client: EsxiClient) -> list[StorageUse]:
    return [use for _key, use in datastore_refs(client)]


def usage(client: EsxiClient) -> NodeUse:
    summary = client.value(HOST, "summary")
    hardware, now = summary.find("hardware"), summary.find("quickStats")
    capacity = number(hardware, "cpuMhz") * number(hardware, "numCpuCores")
    return NodeUse(
        version=text(summary, "config/product/version"),
        cpu_model=text(hardware, "cpuModel"),
        cpus=number(hardware, "numCpuThreads"),
        cpu_cores=number(hardware, "numCpuCores") or None,
        cpu_percent=min(100.0, 100 * number(now, "overallCpuUsage") / capacity) if capacity else 0,
        memory_used=number(now, "overallMemoryUsage") * MIB,
        memory_total=number(hardware, "memorySize"),
        disk_used=0,
        disk_total=0,  # only its datastores count
        uptime=number(now, "uptime"),
        storages=[use for _key, use in datastore_refs(client, fresh=True)],
    )


def resources(client: EsxiClient) -> NodeResources:
    hardware = client.value(HOST, "summary.hardware")
    return NodeResources(
        storages=[
            Storage(s.name, s.content, s.total - s.used, s.total)
            for _k, s in datastore_refs(client, fresh=True)
        ],
        bridges=[n.name for n in networks(client) if not n.management],
        isos=[i.volume for i in images(client)],
        cpus=number(hardware, "numCpuThreads"),
        memory_mib=number(hardware, "memorySize") // MIB,
        pools=[],
        cpu_models=[],
        next_id=0,
    )


# Images


def files_there(client: EsxiClient) -> list[Image]:
    """The disc images of the datastores, and what else was sent from here."""
    sent = []
    for key, use in datastore_refs(client):
        with contextlib.suppress(ApiException):  # nothing was sent to this one yet
            sent += _search(client, key, use.name, f"[{use.name}] {IMAGE_FOLDER}", "*")
    # Only what can be deleted from here too.
    sent = [i for i in sent if _SENT_RE.match(i.volume)]
    found = {i.volume: i for i in [*sent, *images(client)]}
    return sorted(found.values(), key=lambda i: (i.name.lower(), i.volume))


def volumes(client: EsxiClient, storage: str) -> list[Volume]:
    """What the VMs and the disc images take on a datastore, the largest first."""
    found = [
        Volume(i.volume, i.name, None, i.content, "", i.size, None)
        for i in files_there(client)
        if i.storage == storage
    ]
    rows = client.read(HOST, "layoutEx.file", through="vm", of="VirtualMachine")
    for vm, props in rows.items():
        for file in props.get("layoutEx.file", ()):
            path, size = text(file, "name"), number(file, "size")
            if path.startswith(f"[{storage}] ") and size >= _SHOWN:
                kind = _KINDS.get(text(file, "type"), "other")
                name = path.rpartition("/")[2]
                found.append(Volume(path, name, int(vm), kind, "", size, None))
    return sorted(found, key=lambda v: (-v.size, v.volume))


def images(client: EsxiClient) -> list[Image]:
    found = []
    for key, use in datastore_refs(client):
        found += _search(client, key, use.name, f"[{use.name}]", "*.iso")
    return sorted(found, key=lambda i: (i.name.lower(), i.volume))


def _search(
    client: EsxiClient, datastore: Ref, storage: str, top: str, pattern: str
) -> list[Image]:
    found = []
    browser = client.value(datastore, "browser").text or ""
    result = client.run(
        "SearchDatastoreSubFolders_Task",
        ("HostDatastoreBrowser", browser),
        el("datastorePath", top),
        el(
            "searchSpec",
            el(
                "details",
                el("fileType", False),
                el("fileSize", True),
                el("modification", False),
                el("fileOwner", False),
            ),
            el("matchPattern", pattern),
        ),
    )
    for folder in result if result is not None else []:
        at = text(folder, "folderPath")
        at += "" if at.endswith(("/", " ")) else "/" if not at.endswith("]") else " "
        for file in folder.iterfind("file"):
            name = text(file, "path")
            content = "iso" if name.lower().endswith(".iso") else "file"
            size = number(file, "fileSize")
            found.append(Image(f"{at}{name}", name, storage, size, content))
    return found


def prepare_file(
    client: EsxiClient, storage: str, file: Path
) -> Callable[[Task], dict[str, object]]:
    """Check a file of this computer now; the returned job sends it."""
    if not file.is_file():
        raise ApiException(422, "esxi.bad_file", str(file))
    use = next((s for _k, s in datastore_refs(client, fresh=True) if s.name == storage), None)
    if use is None:
        raise ApiException(422, "pve.bad_value", f"no datastore {storage}")
    size, name = file.stat().st_size, stored_name(file.name)
    if size > use.total - use.used:
        raise ApiException(409, "pve.no_space_there", storage)
    volume = f"[{storage}] {IMAGE_FOLDER}/{name}"
    if any(i.volume == volume for i in files_there(client)):
        raise ApiException(409, "esxi.image_exists", name)

    def job(task: Task) -> dict[str, object]:
        with contextlib.suppress(ApiException):  # it is there already
            files.make_folder(client, f"[{storage}] {IMAGE_FOLDER}")
        done = 0

        def on_sent(count: int) -> None:
            nonlocal done
            done += count
            task.measure("sending", done, size)
            task.report(min(1.0, done / (size or 1)), name)

        try:
            client.put(storage, f"{IMAGE_FOLDER}/{name}", file, on_sent)
        except BaseException:
            with contextlib.suppress(ApiException):  # cancelled: nothing half sent stays
                delete_file(client, volume)
            raise
        return {"volume": volume}

    return job


def delete_file(client: EsxiClient, volume: str) -> None:
    """A disc image, or a file of the folder they are sent to: never the disk of a VM."""
    if not _SENT_RE.match(volume):
        check_iso(volume)
    files.delete(client, volume)


# Networks


def networks(client: EsxiClient) -> list[PortGroup]:
    config = client.value(HOST, "config.network")
    cards = {text(p, "key"): text(p, "device") for p in config.iterfind("pnic")}
    uplinks = {
        text(s, "name"): [cards.get(p.text or "", "") for p in s.iterfind("pnic")]
        for s in config.iterfind("vswitch")
    }
    own = {text(v, "portgroup") for v in config.iterfind("vnic")}
    found = []
    for group in config.iterfind("portgroup"):
        name, switch = text(group, "spec/name"), text(group, "spec/vswitchName")
        found.append(
            PortGroup(
                name=name,
                switch=switch,
                vlan=number(group, "spec/vlanId"),
                uplinks=uplinks.get(switch, []),
                management=name in own,
            )
        )
    return sorted(found, key=lambda n: n.name.lower())


def _spec(name: str, switch: str, vlan: int) -> ET.Element:
    return el(
        "portgrp", el("name", name), el("vlanId", vlan), el("vswitchName", switch), el("policy")
    )


def create_network(client: EsxiClient, name: str, switch: str | None, vlan: int) -> None:
    """switch None: a new one with no way out, for VMs among themselves."""
    if not _NET_RE.match(name):
        raise ApiException(422, "esxi.bad_name", f"invalid name: {name}")
    known = networks(client)
    if any(n.name == name for n in known):
        raise ApiException(409, "esxi.network_exists", name)
    config = client.value(HOST, "config.network")
    switches = {text(s, "name") for s in config.iterfind("vswitch")}
    if switch is not None:
        if switch not in switches:
            raise ApiException(422, "pve.bad_value", f"no switch {switch}")
        client.call("AddPortGroup", NETWORKS, _spec(name, switch, vlan))
        return
    new = next(s for i in range(1, 1000) if (s := f"vSwitch{i}") not in switches)
    spec = el("spec", el("numPorts", 128))
    client.call("AddVirtualSwitch", NETWORKS, el("vswitchName", new), spec)
    try:
        client.call("AddPortGroup", NETWORKS, _spec(name, new, vlan))
    except ApiException:
        client.call("RemoveVirtualSwitch", NETWORKS, el("vswitchName", new))
        raise


def _ours(client: EsxiClient, name: str) -> PortGroup:
    found = next((n for n in networks(client) if n.name == name), None)
    if found is None:
        raise ApiException(404, "esxi.no_network", name)
    if found.management:
        raise ApiException(409, "esxi.management_network", name)
    return found


def set_vlan(client: EsxiClient, name: str, vlan: int) -> None:
    group = _ours(client, name)
    client.call("UpdatePortGroup", NETWORKS, el("pgName", name), _spec(name, group.switch, vlan))


def delete_network(client: EsxiClient, name: str) -> None:
    group = _ours(client, name)
    client.call("RemovePortGroup", NETWORKS, el("pgName", name))
    alone = not any(n.switch == group.switch for n in networks(client))
    if alone and not group.uplinks:  # made with it
        client.call("RemoveVirtualSwitch", NETWORKS, el("vswitchName", group.switch))


def power(client: EsxiClient, action: NodePower) -> None:
    method = "RebootHost_Task" if action == "reboot" else "ShutdownHost_Task"
    # Its VMs stop with it, as the confirmation says.
    client.call(method, HOST, el("force", True))


# What happened


def _when(value: str) -> int | None:
    try:
        return int(datetime.fromisoformat(value).timestamp())
    except ValueError:
        return None


def tasks(client: EsxiClient) -> list[TaskRow]:
    """The tasks of the last minutes: the server keeps no older one."""
    listed = client.get(TASKS, "recentTask").get("recentTask")
    rows = []
    for item in listed if listed is not None else ():
        try:
            info = client.get(("Task", item.text or ""), "info").get("info")
        except ApiException:
            continue  # forgotten meanwhile
        if info is None:
            continue
        done = text(info, "state") in ("success", "error")
        rows.append(
            TaskRow(
                id=text(info, "key"),
                kind=text(info, "name").removesuffix("_Task") or text(info, "descriptionId"),
                target=text(info, "entityName"),
                user=text(info, "reason/userName"),
                started=_when(text(info, "startTime") or text(info, "queueTime")) or 0,
                ended=_when(text(info, "completeTime")) if done else None,
                status=text(info, "error/localizedMessage") or ("OK" if done else ""),
                progress=None if done else number(info, "progress") / 100 or None,
            )
        )
    return sorted(rows, key=lambda row: (row.ended is not None, -row.started, row.id))


def log(client: EsxiClient) -> list[LogRow]:
    """The latest events of the server, the last one first."""
    made = client.call("CreateCollectorForEvents", EVENTS, el("filter"))
    collector = ("EventHistoryCollector", text(made, "returnval"))
    try:
        client.call("SetCollectorPageSize", collector, el("maxCount", LATEST_EVENTS))
        page = client.get(collector, "latestPage").get("latestPage")
    finally:
        with contextlib.suppress(ApiException):
            client.call("DestroyCollector", collector)
    events = list(page) if page is not None else []
    events.sort(key=lambda e: -number(e, "key"))
    return [
        LogRow(
            _when(text(event, "createdTime")),
            text(event, "userName"),
            text(event, "vm/name"),
            text(event, "fullFormattedMessage").strip(),
        )
        for event in events
        if text(event, "userName") != _ITSELF
    ]


def check_room(client: EsxiClient, storage: str, needed: int) -> None:
    free = next((s.free for s in resources(client).storages if s.name == storage), None)
    if free is None:
        raise ApiException(404, "esxi.no_datastore", f"no datastore {storage}")
    if needed > free:
        detail = f"{needed} bytes to copy, {free} bytes free on {storage}"
        raise ApiException(409, "pve.no_space_there", detail)
