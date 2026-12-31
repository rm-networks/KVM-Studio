"""The details of a VM a plugin may ask for, wherever the VM is."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from ..context import AppContext
from ..esxi import details as esxi_details
from ..esxi import devices
from ..esxi.client import EsxiClient
from ..plugin_api import Card, Details, Drive
from ..pve import guest_tools, hardware
from ..pve.client import PveClient
from ..pve.guest_files import RemoteFiles
from ..pve.hardware import RemoteHardware
from ..pve.vms import RemoteVm
from ..services import guest_details
from .guest import guest_agent


class _LocalGuest:
    def __init__(self, ctx: AppContext, uuid: str) -> None:
        self._ctx, self._uuid = ctx, uuid

    def query(self, command: str) -> Any:
        return self._ctx.backend.guest_tools.ask_agent(self._uuid, f"guest-{command}", {})


def local(ctx: AppContext, uuid: str) -> Details:
    found = ctx.backend.hardware.get(uuid)
    agent = found.active and ctx.backend.guest_tools.agent_responds(uuid)
    known = Details(
        cards=tuple(Card(n.mac, n.network or "", n.model, n.connected) for n in found.nics),
        drives=(
            *(Drive(d.target, "disk", d.bus, d.path or "") for d in found.disks),
            *(Drive(d.target, "cdrom", d.bus, d.path or "") for d in found.cdroms),
        ),
        agent=agent,
    )
    return (
        guest_details.read(_LocalGuest(ctx, uuid), guest_agent(ctx, uuid), known)
        if agent
        else known
    )


def _hardware(found: RemoteHardware) -> Details:
    return Details(
        cards=tuple(Card(n.mac.lower(), n.bridge, n.model, n.connected) for n in found.nics),
        drives=tuple(
            Drive(d.key, "cdrom" if d.kind == "cdrom" else "disk", d.bus, d.volume)
            for d in found.drives
            if d.kind in ("disk", "cdrom")
        ),
    )


def pve(client: PveClient, vm: RemoteVm) -> Details:
    if vm.container:
        return Details()
    known = _hardware(hardware.get(client, vm))
    if vm.state != "running" or not guest_tools.agent_responds(client, vm):
        return known
    files = RemoteFiles(client, vm)
    return guest_details.read(files, files, replace(known, agent=True))


def esxi(client: EsxiClient, vm: RemoteVm) -> Details:
    known = _hardware(devices.get(client, vm))
    return esxi_details.read(client, vm, known) if vm.state == "running" else known
