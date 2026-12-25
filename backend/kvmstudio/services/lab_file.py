"""A lab as a file: its networks, its VMs and its scripts, without any disk.

The format of the community library, and of the export of the designer. It
holds what is needed to build the lab again elsewhere: no address of a card,
no note, nothing about the computer it comes from. A file comes from anyone,
so every field is bounded, and an unknown one is refused.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from ..backend import Backend, BackendError
from ..backend.common.network_rules import check_vlans
from ..backend.profiles import PROFILES, NicModel, guess_profile
from ..backend.types import MAX_NICS, MAX_VLANS, EditableKind, GatewayMode, NetworkInfo
from ..config import Config
from ..errors import ApiException
from . import labs
from .lab_map import MapVm, fits, layout, read
from .scripts import ScriptContent

MAX_FILE = 1024 * 1024
FORMAT = "kvm-studio-lab"

Name = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,49}$")]
VmName = Annotated[
    str, StringConstraints(pattern=r"^[A-Za-z0-9]([A-Za-z0-9 ._-]{0,58}[A-Za-z0-9])?$")
]
# No control character: libvirt keeps these texts in XML, which has none.
Line = Annotated[str, StringConstraints(max_length=200, pattern=r"^[^\x00-\x1f\ufffe\uffff]*$")]
Text = Annotated[
    str,
    StringConstraints(max_length=8000, pattern=r"^[^\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]*$"),
]
Address = Annotated[str, StringConstraints(max_length=18)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LabTexts(_Strict):
    title: Line = ""
    summary: Line = ""
    description: Text = ""


class LabDhcp(_Strict):
    start: Address
    end: Address


class LabNetwork(_Strict):
    name: Name
    kind: EditableKind | Literal["bridged"]
    # None: none on this network, or a free one for a bridged network.
    subnet: Address | None = None
    host_adapter: bool = True
    host_ip: Address | None = None
    dhcp: LabDhcp | None = None
    gateway: GatewayMode | None = None
    gateway_ip: Address | None = None
    vlans: bool = False
    x: int | None = None
    y: int | None = None


class LabNic(_Strict):
    network: Name
    # None: the usual one of the system.
    model: NicModel | None = None
    vlans: list[int] = Field(default=[], max_length=MAX_VLANS)
    # Kept for this card by the DHCP server of the network.
    address: Address | None = None


class LabMachine(_Strict):
    name: VmName
    profile: str
    memory_mib: int = Field(ge=64, le=1024 * 1024)
    vcpus: int = Field(ge=1, le=256)
    disk_gib: int = Field(ge=1, le=16384)
    nics: list[LabNic] = Field(default=[], max_length=MAX_NICS)
    # What it is for, and what to install on it: becomes its notes.
    role: Text = ""
    # The page to get its installation image from.
    image: Annotated[str, StringConstraints(max_length=300, pattern=r"^(https://\S+)?$")] = ""
    rank: int | None = Field(default=None, ge=1, le=labs.MAX_RANK)
    pause: int = Field(default=0, ge=0, le=labs.MAX_PAUSE)
    x: int | None = None
    y: int | None = None


class LabFile(_Strict):
    format: Literal["kvm-studio-lab"] = "kvm-studio-lab"
    version: Literal[1] = 1
    title: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    summary: Line = ""
    description: Text = ""
    author: Line = ""
    # The same texts in French, when there are.
    fr: LabTexts | None = None
    networks: list[LabNetwork] = Field(max_length=50)
    vms: list[LabMachine] = Field(max_length=100)
    scripts: list[ScriptContent] = Field(default=[], max_length=50)

    @model_validator(mode="after")
    def _together(self) -> Self:
        networks = {n.name: n for n in self.networks}
        if len(networks) != len(self.networks):
            raise ValueError("two networks have the same name")
        if len({vm.name.lower() for vm in self.vms}) != len(self.vms):
            raise ValueError("two virtual machines have the same name")
        for network in self.networks:
            _addresses(network)
        kept: set[tuple[str, str]] = set()
        for vm in self.vms:
            if vm.profile not in PROFILES:
                raise ValueError(f"{vm.name}: unknown system {vm.profile}")
            for nic in vm.nics:
                joined = networks.get(nic.network)
                if joined is None:
                    raise ValueError(f"{vm.name}: no network {nic.network}")
                try:
                    check_vlans(tuple(nic.vlans))
                except BackendError as exc:
                    raise ValueError(f"{vm.name}: {exc.detail}") from exc
                if nic.vlans and not joined.vlans:
                    raise ValueError(f"{vm.name}: VLANs are off on {nic.network}")
                if nic.address and ipaddress.IPv4Address(nic.address) not in _subnet(joined):
                    raise ValueError(f"{vm.name}: {nic.address} is not in {nic.network}")
                if nic.address and (nic.network, nic.address) in kept:
                    raise ValueError(f"{vm.name}: {nic.address} is given twice")
                kept.add((nic.network, nic.address or vm.name))
        return self


def _subnet(network: LabNetwork) -> ipaddress.IPv4Network:
    return ipaddress.IPv4Network(network.subnet or "0.0.0.0/32")


def _addresses(network: LabNetwork) -> None:
    subnet = ipaddress.IPv4Network(network.subnet) if network.subnet else None
    own = [network.host_ip, network.gateway_ip]
    if network.dhcp:
        own += [network.dhcp.start, network.dhcp.end]
    for address in filter(None, own):
        if subnet is None or ipaddress.IPv4Address(address) not in subnet:
            raise ValueError(f"{network.name}: {address} is not in its subnet")


# From this computer


def export(backend: Backend, config: Config, folder: str, title: str) -> LabFile:
    """The lab of a folder, with the networks its VMs are on."""
    found = read(backend, config, folder)
    used = {nic.network for vm in found.vms for nic in vm.nics}
    places = layout()
    names = _Names(50)
    # The file has stricter names than libvirt.
    called = {n.name: names.of(n.name, "network") for n in found.networks if n.name in used}
    networks: list[LabNetwork] = []
    for n in found.networks:
        if n.name not in used:
            continue
        x, y = places.get(f"n:{n.name}", (None, None))
        if n.kind == "bridged" or n.kind == "other":
            # Joins something of this computer only: the other one has its own.
            networks.append(LabNetwork(name=called[n.name], kind="bridged", x=x, y=y))
            continue
        networks.append(
            LabNetwork(
                name=called[n.name],
                kind=n.kind,
                subnet=n.subnet,
                host_adapter=n.host_ip is not None,
                host_ip=n.host_ip,
                dhcp=LabDhcp(start=n.dhcp.start, end=n.dhcp.end) if n.dhcp else None,
                gateway=n.gateway if _inside(n.gateway_ip, n) else None,
                gateway_ip=n.gateway_ip if _inside(n.gateway_ip, n) else None,
                vlans=n.vlans,
                x=x,
                y=y,
            )
        )
    ranks = {v.vm.uuid: v.place for v in labs.lab(backend, config, folder)}
    records = {r.summary.uuid: r.metadata for r in backend.vms.records()}
    on = {called[n.name]: n for n in found.networks if n.name in called}
    with_vlans = {n.name for n in networks if n.vlans}
    machines = _Names(60)
    vms = []
    for vm in found.vms:
        place = ranks.get(vm.uuid, labs.Place())
        x, y = places.get(f"v:{vm.uuid}", (None, None))
        vms.append(
            LabMachine(
                name=machines.of(vm.name, "vm"),
                profile=_profile(records.get(vm.uuid, {}), vm),
                memory_mib=max(64, vm.memory_mib),
                vcpus=vm.vcpus,
                disk_gib=_disk_gib(backend, config, vm.uuid),
                nics=[
                    LabNic(
                        network=called[nic.network],
                        model=nic.model if nic.model in _MODELS else None,  # type: ignore[arg-type]
                        # Tags that do nothing here are not passed on.
                        vlans=list(nic.vlans) if called[nic.network] in with_vlans else [],
                        address=nic.reserved
                        if nic.reserved and _inside(nic.reserved, on[called[nic.network]])
                        else None,
                    )
                    for nic in vm.nics
                    if nic.network in called
                ],
                rank=place.rank,
                pause=place.pause,
                x=x,
                y=y,
            )
        )
    return LabFile(title=title, networks=networks, vms=vms)


_MODELS = ("virtio", "e1000e", "rtl8139", "vmxnet3")


class _Names:
    """Names a file takes, each of them once."""

    def __init__(self, most: int) -> None:
        self._most = most
        self._taken: set[str] = set()

    def of(self, name: str, instead: str) -> str:
        spaces = "" if self._most == 50 else " "
        cleaned = re.sub(rf"[^A-Za-z0-9{spaces}._-]", "-", name)[: self._most].strip(" ._-")
        return free_name(cleaned or instead, self._taken, self._most)


def free_name(name: str, taken: set[str], most: int) -> str:
    """name, or name-2, name-3... The one found is taken from then on."""
    number, found = 1, name
    while found.casefold() in taken:
        number += 1
        found = f"{name[: most - len(str(number)) - 1]}-{number}"
    taken.add(found.casefold())
    return found


def _inside(address: str | None, network: NetworkInfo) -> bool:
    if address is None:
        return True
    return bool(network.subnet) and ipaddress.IPv4Address(address) in ipaddress.IPv4Network(
        network.subnet or "", strict=False
    )


def _profile(metadata: dict[str, str], vm: MapVm) -> str:
    """The kind of system; for a VM made elsewhere, what its name and cards tell."""
    known = metadata.get("profile", "")
    if known in PROFILES:
        return known
    guess = guess_profile(vm.name)
    if guess != "other":
        return guess
    return "linux" if any(nic.model == "virtio" for nic in vm.nics) else "other"


def _disk_gib(backend: Backend, config: Config, uuid: str) -> int:
    """The size of its first disk: a lab gives one to each VM."""
    try:
        disks = backend.hardware.get(uuid).disks
        size = backend.disks.size(config, uuid, disks[0].target).capacity if disks else 0
    except (ApiException, BackendError):
        size = 0
    return min(max(1, -(-size // 1024**3)), 16384) if size else 20


def places_of(
    lab: LabFile, names: dict[str, str], uuids: dict[str, str]
) -> dict[str, tuple[int, int]]:
    """Where the file puts the boxes, under the names they were given here."""
    found = {}
    for network in lab.networks:
        if network.x is not None and network.y is not None and fits(network.x, network.y):
            found[f"n:{names[network.name]}"] = (network.x, network.y)
    for vm in lab.vms:
        if vm.name in uuids and vm.x is not None and vm.y is not None and fits(vm.x, vm.y):
            found[f"v:{uuids[vm.name]}"] = (vm.x, vm.y)
    return found
