"""What the network lab designer shows: the networks, the VMs and their cards.

Where the boxes were put is only a matter of display: it is kept in a small
file of KVM Studio, apart from the networks and from the VMs.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from ..backend import Backend, BackendError
from ..backend.types import NetworkInfo, Reservation
from ..config import Config
from ..private_files import write_private
from . import labs
from .folder_order import state_dir
from .vm_view import all_vms

# Far enough for any screen, and no more.
MAX_AT = 20_000
MAX_BOXES = 2000
_lock = threading.Lock()


@dataclass(frozen=True, slots=True)
class MapNic:
    mac: str
    # None: joined to something else than a network of libvirt.
    network: str | None
    model: str
    connected: bool
    vlans: tuple[int, ...] = ()
    # Given by the DHCP server of the network, and kept there for this card.
    address: str = ""
    reserved: str = ""


@dataclass(slots=True)
class MapVm:
    uuid: str
    name: str
    state: str
    folder: str
    memory_mib: int
    vcpus: int
    nics: list[MapNic] = field(default_factory=list)


@dataclass(slots=True)
class LabMap:
    networks: list[NetworkInfo]
    vms: list[MapVm]
    reservations: dict[str, list[Reservation]]


def read(backend: Backend, config: Config, folder: str) -> LabMap:
    """Every network, and the VMs of a folder of the library ("" for all of them)."""
    networks = sorted(backend.networks.all(), key=lambda n: n.name.casefold())
    reserved: dict[str, list[Reservation]] = {}
    given: dict[str, dict[str, str]] = {}
    for network in networks:
        if network.dhcp is None:
            continue
        try:
            if backend.capabilities.dhcp_reservations:
                reserved[network.name] = backend.networks.reservations(network.name)
            given[network.name] = backend.networks.leases(network.name) or {}
        except BackendError:
            continue  # removed or stopped meanwhile
    vms = []
    # The whole library: what is on a network counts, even kept elsewhere.
    inside = [item.vm for item in labs.lab(backend, config, folder)] if folder else None
    for vm in inside if inside is not None else all_vms(backend, config):
        try:
            cards = backend.hardware.get(vm.uuid).nics
        except BackendError:
            continue
        shown = MapVm(vm.uuid, vm.name, vm.state, vm.folder, vm.memory_mib, vm.vcpus)
        for nic in cards:
            mac, network_name = nic.mac.lower(), nic.network or ""
            kept = {r.mac.lower(): r.ip for r in reserved.get(network_name, [])}
            shown.nics.append(
                MapNic(
                    nic.mac,
                    nic.network,
                    nic.model,
                    nic.connected,
                    nic.vlans,
                    given.get(network_name, {}).get(mac, ""),
                    kept.get(mac, ""),
                )
            )
        vms.append(shown)
    return LabMap(networks, vms, reserved)


# Where the boxes are


def _path() -> Path:
    return state_dir() / "lab-layout.json"


def layout() -> dict[str, tuple[int, int]]:
    """Box ("n:<network>" or "v:<uuid>") -> where it was put."""
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        return {
            str(box): (int(at[0]), int(at[1])) for box, at in data.items() if fits(at[0], at[1])
        }
    except (OSError, ValueError, TypeError, LookupError, AttributeError):
        return {}


def fits(x: float, y: float) -> bool:
    return 0 <= x <= MAX_AT and 0 <= y <= MAX_AT


def move(boxes: Mapping[str, tuple[int, int]], known: set[str]) -> None:
    """Remember these places; those of what no longer exists are forgotten."""
    with _lock:
        kept = {box: at for box, at in layout().items() if box in known}
        kept |= {box: at for box, at in boxes.items() if box in known and fits(*at)}
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        write_private(path, json.dumps(dict(list(kept.items())[:MAX_BOXES])).encode())
