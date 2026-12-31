"""What the guest of a VM of an ESXi server says of itself, through its tools."""

from __future__ import annotations

from dataclasses import replace

from ..plugin_api import Details, GuestDisk, GuestSystem, Interface
from ..pve.vms import RemoteVm
from ..services.guest_details import addresses
from .client import EsxiClient, number, text
from .vms import vm_ref


def read(client: EsxiClient, vm: RemoteVm, known: Details) -> Details:
    """The server keeps the last answer: only one from tools that run is told."""
    guest = client.get(vm_ref(vm), "guest").get("guest")
    if guest is None or text(guest, "toolsRunningStatus") != "guestToolsRunning":
        return known
    system = None
    if name := text(guest, "guestFullName"):
        system = GuestSystem(
            id=text(guest, "guestId"), name=name, host_name=text(guest, "hostName")
        )
    cards, stacks = guest.findall("net"), guest.findall("ipStack")
    interfaces = tuple(
        Interface(
            "",
            text(card, "macAddress").lower(),
            addresses(
                [
                    (text(ip, "ipAddress"), number(ip, "prefixLength"))
                    for ip in card.iterfind("ipConfig/ipAddress")
                ]
            ),
        )
        for card in cards
        # The cards of the VM: the others are those the guest made for itself.
        if text(card, "deviceConfigId") != "-1"
    )
    gateways = [
        text(route, "gateway/ipAddress")
        for stack in stacks
        for route in stack.iterfind("ipRouteConfig/ipRoute")
        if text(route, "network") and number(route, "prefixLength") == 0
    ]
    servers = [
        ip.text or "" for stack in stacks for ip in stack.iterfind("dnsConfig/ipAddress")
    ] + [ip.text or "" for card in cards for ip in card.iterfind("dnsConfig/ipAddress")]
    disks = tuple(
        GuestDisk(
            mount=text(disk, "diskPath"),
            file_system=text(disk, "filesystemType"),
            size=number(disk, "capacity"),
            used=number(disk, "capacity") - number(disk, "freeSpace"),
        )
        for disk in guest.iterfind("disk")
    )
    # Its tools say nothing of what they did not look at: not the same as none.
    return replace(
        known,
        agent=True,
        system=system,
        interfaces=interfaces if cards else None,
        gateways=tuple(dict.fromkeys(filter(None, gateways))) if stacks else None,
        dns=tuple(dict.fromkeys(filter(None, servers))) if stacks else None,
        disks=disks or None,
    )
