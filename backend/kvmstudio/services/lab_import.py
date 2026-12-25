"""A lab built from its file: networks, then VMs, then what goes with them (F-136).

First a plan, which changes nothing and says what each network and VM will be
called here. Then the work, as a task: what it made is taken away again when a
step fails, so that a lab is there or is not. Its scripts are added to the
library of scripts; none is ever run from here.
"""

from __future__ import annotations

import contextlib
import ipaddress
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

from .. import rules
from ..backend import Backend, BackendError, NotFound
from ..backend.profiles import PROFILES
from ..backend.types import (
    DhcpRange,
    NetworkInfo,
    NetworkSpec,
    NewVm,
    NicChoice,
    Reservation,
)
from ..config import Config
from ..errors import ApiException
from ..paths import confine, library_root
from . import easy_install, lab_map, labs
from .answers import Answers
from .deletion import delete_vm
from .lab_file import LabFile, LabMachine, LabNetwork, free_name, places_of
from .library import create_folder, remove_empty_dirs
from .scripts import Scripts
from .tasks import Task

Action = Literal["create", "reuse", "subnet", "bridged", "no_bridged", "not_here"]


@dataclass(frozen=True, slots=True)
class PlannedNetwork:
    name: str
    # create: as in the file. reuse: the same one is already here. subnet: its
    # addresses are taken here, by detail. bridged: this computer's own.
    action: Action
    here: str
    detail: str = ""


@dataclass(frozen=True, slots=True)
class PlannedVm:
    name: str
    here: str


@dataclass(frozen=True, slots=True)
class LabPlan:
    networks: list[PlannedNetwork]
    vms: list[PlannedVm]


def _same(network: LabNetwork, here: NetworkInfo, *, addressing: bool) -> bool:
    """addressing: the backend keeps every address asked for. Windows gives fewer of them,
    and none at all without a DHCP server."""
    dhcp = (here.dhcp.start, here.dhcp.end) if here.dhcp else None
    wanted = (network.dhcp.start, network.dhcp.end) if network.dhcp else None
    if not addressing and wanted and dhcp:
        wanted, dhcp = (wanted[0], ""), (dhcp[0], "")
    return (
        network.kind == here.kind
        and (network.subnet == here.subnet or not (addressing or wanted))
        and wanted == dhcp
        and (network.host_ip in (None, here.host_ip))
        and network.vlans == here.vlans
        and network.gateway in (None, here.gateway)
        and network.gateway_ip in (None, here.gateway_ip)
    )


def plan(backend: Backend, lab: LabFile) -> LabPlan:
    here = backend.networks.all()
    able = backend.capabilities
    vlans = able.vlans and backend.host.info().vlans
    bridged = next((n for n in here if n.kind == "bridged"), None)
    taken = {n.name.casefold() for n in here}
    used = [(n.name, ipaddress.IPv4Network(n.subnet, strict=False)) for n in here if n.subnet]
    ours = {n.bridge for n in here}
    used += [
        (card, address.network)
        for card, address in backend.platform.network_state().addresses
        if card not in ours
    ]
    networks = []
    for network in lab.networks:
        if network.kind == "bridged":
            action: Action = "bridged" if bridged else "no_bridged"
            networks.append(PlannedNetwork(network.name, action, bridged.name if bridged else ""))
            continue
        if (network.vlans and not vlans) or (network.kind == "routed" and not able.routed_network):
            networks.append(PlannedNetwork(network.name, "not_here", ""))
            continue
        twin = next(
            (
                n
                for n in here
                if n.name == network.name and _same(network, n, addressing=able.network_addressing)
            ),
            None,
        )
        if twin is not None:
            networks.append(PlannedNetwork(network.name, "reuse", twin.name))
            continue
        name = free_name(network.name, taken, 50)
        subnet = ipaddress.IPv4Network(network.subnet) if network.subnet else None
        clash = next((who for who, other in used if subnet and subnet.overlaps(other)), None)
        action = "subnet" if clash else "create"
        networks.append(PlannedNetwork(network.name, action, name, clash or ""))
        if subnet:
            used.append((name, subnet))
    names = {vm.name.casefold() for vm in backend.vms.summaries()}
    return LabPlan(networks, [PlannedVm(vm.name, free_name(vm.name, names, 60)) for vm in lab.vms])


@dataclass(frozen=True, slots=True)
class Choices:
    folder: str
    # Network of the file -> network of this computer, instead of a new one.
    networks: dict[str, str] = field(default_factory=dict)
    # VM of the file -> its installation image; those not in it get none.
    images: dict[str, str] = field(default_factory=dict)
    # VMs whose system installs itself, with this account.
    unattended: frozenset[str] = frozenset()
    answers: Callable[[str], Answers] | None = None
    scripts: bool = True


Job = Callable[[Task], dict[str, Any]]


def prepare(
    backend: Backend, config: Config, scripts: Scripts, lab: LabFile, wanted: Choices
) -> Job:
    """Everything that can be refused is refused here, before anything is made."""
    planned = plan(backend, lab)
    known = {n.name: n for n in backend.networks.all()}
    where: dict[str, str] = {}
    fresh: list[tuple[LabNetwork, str]] = []
    joined = {nic.network for vm in lab.vms for nic in vm.nics}
    for network, there in zip(lab.networks, planned.networks, strict=True):
        chosen = wanted.networks.get(network.name, "")
        if chosen:
            if chosen not in known:
                raise NotFound("libvirt.no_network", f"network {chosen} not found")
            tagged = any(n.vlans for vm in lab.vms for n in vm.nics if n.network == network.name)
            if tagged and not known[chosen].vlans:
                raise ApiException(409, "net.no_vlans", f"VLANs are off on {chosen}")
            where[network.name] = chosen
        elif there.action == "subnet":
            raise ApiException(
                409, "lab.subnet_taken", f"{network.name} ({network.subnet}): {there.detail}"
            )
        elif there.action == "not_here":
            raise ApiException(409, "lab.not_here", network.name)
        elif there.action == "no_bridged":
            if network.name in joined:
                raise ApiException(409, "lab.no_bridged", network.name)
        else:
            where[network.name] = there.here
            if there.action == "create":
                fresh.append((network, there.here))
    names = {v.name: v.here for v in planned.vms}
    machines = [(vm, _new_vm(vm, names[vm.name], where, wanted, config)) for vm in lab.vms]
    for vm, _new in machines:
        if vm.name in wanted.unattended and (wanted.answers is None or not _new.iso):
            raise ApiException(422, "easy.unknown_media", f"{vm.name}: an image is needed")

    def job(task: Task) -> dict[str, Any]:
        made_networks: list[str] = []
        made: dict[str, str] = {}
        kept_scripts: list[str] = []
        steps = max(1, len(fresh) + len(machines))
        made_folder = _new_folder(config, wanted.folder)
        try:
            for i, (network, name) in enumerate(fresh):
                task.report(i / steps, name)
                backend.networks.create(name, backend.networks.free_number(), _spec(network))
                made_networks.append(name)
            for i, (vm, new) in enumerate(machines, len(fresh)):
                task.report(i / steps, new.name)
                # The disks and the cards first: what installs itself starts at once.
                made[vm.name] = _make(backend, config, vm, new, where, wanted)
            if wanted.scripts:
                kept_scripts += [scripts.add(script).id for script in lab.scripts]
        except BaseException:
            _undo(backend, config, scripts, list(made.values()), made_networks, kept_scripts)
            if made_folder is not None:
                remove_empty_dirs(made_folder)
            raise
        boxes = places_of(lab, where, made)
        with contextlib.suppress(OSError):  # only a matter of display: the lab is there
            lab_map.move(boxes, set(lab_map.layout()) | set(boxes))
        return {"vms": list(made.values()), "networks": made_networks}

    return job


def _new_folder(config: Config, folder: str) -> Path | None:
    """The folder of the lab; None when it was there already."""
    root = library_root(config)
    if not folder or root is None or (root / folder).is_dir():
        return None
    return root / create_folder(config, folder)


def _new_vm(
    vm: LabMachine, name: str, where: dict[str, str], wanted: Choices, config: Config
) -> NewVm:
    profile = PROFILES[vm.profile]
    iso = wanted.images.get(vm.name) or None
    if iso:
        path = confine(iso, config)
        rules.iso_from_a_library(path, config, iso)
        iso = str(path)
    return NewVm(
        name=name,
        folder=wanted.folder,
        profile=profile.id,
        iso=iso,
        existing_disk=None,
        disk_gib=vm.disk_gib,
        disk_bus=profile.disk_bus,
        disk_format="qcow2",
        preallocate=False,
        memory_mib=vm.memory_mib,
        vcpus=vm.vcpus,
        nics=[NicChoice(where[n.network], n.model or profile.nic_model) for n in vm.nics],
        uefi=profile.uefi,
        secure_boot=profile.secure_boot,
        tpm=profile.tpm,
    )


def _spec(network: LabNetwork) -> NetworkSpec:
    if network.kind == "bridged":
        raise ApiException(409, "lab.no_bridged", network.name)
    return NetworkSpec(
        network.kind,
        ipaddress.IPv4Network(network.subnet) if network.subnet else None,
        network.host_adapter,
        DhcpRange(network.dhcp.start, network.dhcp.end) if network.dhcp else None,
        network.host_ip,
        network.gateway,
        network.gateway_ip if network.gateway == "custom" else None,
        network.vlans,
    )


def _make(
    backend: Backend,
    config: Config,
    vm: LabMachine,
    new: NewVm,
    where: dict[str, str],
    wanted: Choices,
) -> str:
    unattended = vm.name in wanted.unattended and wanted.answers is not None
    if unattended and wanted.answers is not None:
        edition = easy_install.usual_edition(easy_install.media(config, new.iso or ""))
        answers = replace(wanted.answers(new.name), edition=edition)
        uuid = easy_install.create(backend, config, new, answers)
    else:
        uuid = backend.creation.create(config, new)
    try:
        cards = backend.hardware.get(uuid).nics
        for nic, card in zip(vm.nics, cards, strict=True):
            if nic.vlans:
                backend.hardware.update_nic(uuid, card.mac, vlans=tuple(nic.vlans))
            if nic.address and backend.capabilities.dhcp_reservations:
                _keep_address(backend, where[nic.network], card.mac, nic.address, new.name)
        if vm.role:
            backend.hardware.set_notes(uuid, vm.role)
        if vm.rank or vm.pause:
            labs.set_places(backend, {uuid: labs.Place(vm.rank, vm.pause)})
    except BaseException:
        _remove_vm(backend, config, uuid)
        raise
    return uuid


def _keep_address(backend: Backend, network: str, mac: str, address: str, name: str) -> None:
    kept = backend.networks.reservations(network)
    if any(r.ip == address for r in kept):
        return  # a network that was here already: its own reservations stay
    host = "".join(c if c.isalnum() else "-" for c in name).strip("-")[:63]
    backend.networks.set_reservations(network, [*kept, Reservation(mac, address, host)])


def _remove_vm(backend: Backend, config: Config, uuid: str) -> None:
    with contextlib.suppress(BackendError, ApiException, OSError):
        if any(v.uuid == uuid and v.state != "shutoff" for v in backend.vms.summaries()):
            backend.vms.power(uuid, "poweroff")
        delete_vm(backend, uuid, config, delete_files=True)


def _undo(
    backend: Backend,
    config: Config,
    scripts: Scripts,
    vms: list[str],
    networks: list[str],
    added: list[str],
) -> None:
    """Only what this import made, and which nothing else can use yet."""
    for uuid in vms:
        _remove_vm(backend, config, uuid)
    for name in networks:
        with contextlib.suppress(BackendError):
            backend.networks.delete(name)
    for script in added:
        with contextlib.suppress(ApiException):
            scripts.remove(script)
