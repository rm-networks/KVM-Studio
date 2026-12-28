"""The VMs of an ESXi server: listing, power, creation, snapshots, console."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Literal

from ..errors import ApiException
from ..pve.snapshots import RemoteSnapshot
from ..pve.vms import ConsoleTicket, NewRemoteVm, Power, RemoteVm, State
from . import devices
from .client import FOLDER, HOST, EsxiClient, Ref, el, number, text

_STATES: dict[str, State] = {
    "poweredOn": "running",
    "poweredOff": "shutoff",
    "suspended": "suspended",
}
# Method of the VM, and whether it is a task to follow.
_POWER: dict[Power, tuple[str, bool]] = {
    "start": ("PowerOnVM_Task", True),
    "poweroff": ("PowerOffVM_Task", True),
    "reset": ("ResetVM_Task", True),
    "suspend": ("SuspendVM_Task", True),
    "shutdown": ("ShutdownGuest", False),
    "reboot": ("RebootGuest", False),
}
GUESTS = {
    "l26": "other6xLinux64Guest",
    "win11": "windows11_64Guest",
    "win10": "windows9_64Guest",
    "win8": "windows8_64Guest",
    "win7": "windows7_64Guest",
    "other": "otherGuest64",
}
_NAME_RE = re.compile(r"^[^\x00-\x1f/\\%]{1,80}$")


def check_name(name: str) -> str:
    if not _NAME_RE.match(name) or not name.strip():
        raise ApiException(422, "esxi.bad_name", f"invalid name: {name}")
    return name


def vm_ref(vm: RemoteVm) -> Ref:
    return "VirtualMachine", str(vm.vmid)


def list_vms(client: EsxiClient) -> list[RemoteVm]:
    places = client.places()
    found = [vm for place in places for vm in _vms_of(place, movable=len(places) > 1)]
    return sorted(found, key=lambda v: (v.name.lower(), v.vmid))


def _vms_of(client: EsxiClient, *, movable: bool) -> list[RemoteVm]:
    found = client.read(
        HOST, "summary.config", "runtime.powerState", through="vm", of="VirtualMachine"
    )
    vms = []
    for vmid, props in found.items():
        config = props.get("summary.config")
        state = props.get("runtime.powerState")
        # Nothing to say of a VM whose files cannot be read.
        if config is None or not vmid.isdigit():
            continue
        vms.append(
            RemoteVm(
                vmid=int(vmid),
                name=text(config, "name"),
                node=client.node,
                state=_STATES.get(state.text or "" if state is not None else "", "unknown"),
                template=text(config, "template") == "true",
                vcpus=number(config, "numCpu"),
                memory_mib=number(config, "memorySizeMB"),
                movable=movable and text(config, "template") != "true",
            )
        )
    return vms


def find(client: EsxiClient, vmid: int) -> RemoteVm:
    for vm in list_vms(client):
        if vm.vmid == vmid:
            return vm
    raise ApiException(404, "pve.no_vm", f"no VM {vmid} on this server")


def power(client: EsxiClient, vm: RemoteVm, action: Power) -> None:
    if action not in _POWER:
        raise ApiException(422, "esxi.no_pause", "ESXi suspends a VM, it does not pause it")
    method, follow = _POWER[action]
    if follow:
        client.run(method, vm_ref(vm))
    else:
        client.call(method, vm_ref(vm))


def create(client: EsxiClient, new: NewRemoteVm) -> RemoteVm:
    plan = devices.Plan([])
    plan.add_disk(new.bus, new.storage, new.disk_gib)
    if new.iso:
        plan.add_cdrom(new.iso)
    if new.bridge:
        plan.add_nic(new.nic_model, new.bridge)
    spec = el(
        "config",
        el("name", check_name(new.name)),
        el("guestId", GUESTS[new.ostype]),
        el("annotation", new.notes) if new.notes else None,
        el("files", el("vmPathName", f"[{devices.check_datastore(new.storage)}]")),
        el("numCPUs", new.cores * new.sockets),
        el("numCoresPerSocket", new.cores),
        el("memoryMB", new.memory_mib),
        *plan.changes,
        el("firmware", "efi" if new.uefi else "bios"),
    )
    made = client.run("CreateVM_Task", FOLDER, spec, *client.beside())
    vm = find(client, int(made.text or 0) if made is not None else 0)
    if new.start:
        power(client, vm, "start")
        vm = find(client, vm.vmid)
    return vm


def delete(client: EsxiClient, vm: RemoteVm) -> None:
    if vm.state != "shutoff":
        raise ApiException(409, "vm.not_shut_off", "Shut the VM down first")
    client.run("Destroy_Task", vm_ref(vm))


def console(client: EsxiClient, vm: RemoteVm) -> ConsoleTicket:
    answer = client.call("AcquireTicket", vm_ref(vm), el("ticketType", "webmks"))
    path = f"/ticket/{text(answer, 'returnval/ticket')}"
    host = text(answer, "returnval/host")
    if not client.vcenter or not host:
        return ConsoleTicket(path, "")
    port = number(answer.find("returnval"), "port") or 443
    client.trust(f"{host}:{port}", text(answer, "returnval/sslThumbprint"))
    return ConsoleTicket(path, "", at=(host, port))


# Snapshots


def _snapshots(client: EsxiClient, vm: RemoteVm) -> tuple[str, dict[str, RemoteSnapshot]]:
    """The current one, and all of them by identifier."""
    tree = client.get(vm_ref(vm), "snapshot").get("snapshot")
    if tree is None:
        return "", {}
    current = text(tree, "currentSnapshot")
    found: dict[str, RemoteSnapshot] = {}

    def walk(rows: list[ET.Element], parent: str | None) -> None:
        for row in rows:
            key, name = text(row, "snapshot"), text(row, "name")
            created = datetime.fromisoformat(text(row, "createTime"))
            found[key] = RemoteSnapshot(
                name=name,
                description=text(row, "description"),
                created=int(created.timestamp()),
                memory=text(row, "state") == "poweredOn",
                parent=parent,
                current=key == current,
            )
            walk(row.findall("childSnapshotList"), name)

    walk(tree.findall("rootSnapshotList"), None)
    return current, found


def snapshots(client: EsxiClient, vm: RemoteVm) -> list[RemoteSnapshot]:
    return sorted(_snapshots(client, vm)[1].values(), key=lambda s: (s.created, s.name))


def take_snapshot(
    client: EsxiClient, vm: RemoteVm, name: str, description: str, *, memory: bool
) -> None:
    if any(s.name == name for s in snapshots(client, vm)):
        raise ApiException(409, "snapshot.exists", name)
    client.run(
        "CreateSnapshot_Task",
        vm_ref(vm),
        el("name", check_name(name)),
        el("description", description),
        el("memory", memory and vm.state == "running"),
        el("quiesce", False),
    )


def on_snapshot(
    client: EsxiClient, vm: RemoteVm, name: str, action: Literal["revert", "delete"]
) -> None:
    keys = [key for key, s in _snapshots(client, vm)[1].items() if s.name == name]
    if len(keys) != 1:  # another tool may give the same name twice
        code = "esxi.same_name" if keys else "esxi.no_snapshot"
        raise ApiException(409 if keys else 404, code, name)
    target = ("VirtualMachineSnapshot", keys[0])
    if action == "revert":
        client.run("RevertToSnapshot_Task", target)
    else:
        client.run("RemoveSnapshot_Task", target, el("removeChildren", False))
