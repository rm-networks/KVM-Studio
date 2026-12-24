"""Which VMs are on which network: for the diagram, and before a network changes."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..backend import Backend, BackendError
from ..backend.types import NetworkInfo


@dataclass(frozen=True, slots=True)
class Plug:
    network: str
    mac: str
    connected: bool


@dataclass(slots=True)
class MappedVm:
    uuid: str
    name: str
    state: str
    plugs: list[Plug] = field(default_factory=list)


def network_map(backend: Backend) -> tuple[list[NetworkInfo], list[MappedVm]]:
    """Every network, and the VMs with at least one card on one of them."""
    networks = sorted(backend.networks.all(), key=lambda n: n.name)
    known = {n.name for n in networks}
    vms = []
    for summary in backend.vms.summaries():
        try:
            nics = backend.hardware.get(summary.uuid).nics
        except BackendError:
            continue  # removed meanwhile
        plugs = [Plug(n.network, n.mac, n.connected) for n in nics if n.network in known]
        if plugs:
            vms.append(MappedVm(summary.uuid, summary.name, summary.state, plugs))
    return networks, sorted(vms, key=lambda v: v.name.lower())
