from __future__ import annotations

import ipaddress
from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ..backend import BackendError
from ..backend import types as model
from ..backend.types import (
    BRIDGE_PREFIX,
    MAX_NUMBER,
    DhcpRange,
    EditableKind,
    GatewayMode,
    NetworkInfo,
    NetworkKind,
    NetworkSpec,
    default_dhcp,
)
from ..context import Context
from ..errors import ApiException
from ..services import net_check
from ..services import network_map as maps

router = APIRouter(prefix="/networks", tags=["networks"])


class Dhcp(BaseModel):
    start: str
    end: str


class Network(BaseModel):
    name: str
    kind: NetworkKind
    forward_mode: str | None
    bridge: str | None
    managed: bool
    active: bool
    autostart: bool
    persistent: bool
    subnet: str | None
    host_ip: str | None
    dhcp: Dhcp | None
    gateway: GatewayMode = "host"
    gateway_ip: str | None = None
    interface: str | None = None


class HostCard(BaseModel):
    name: str
    description: str
    wireless: bool
    connected: bool
    default: bool


class BridgedNetwork(BaseModel):
    # The card of this computer it joins.
    interface: str


class NetworkSettings(BaseModel):
    kind: EditableKind
    subnet: str | None = None
    host_adapter: bool = True
    dhcp: Dhcp | None = None
    host_ip: str | None = None
    # None: libvirt's default (the host on NAT, no gateway on host-only).
    gateway: GatewayMode | None = None
    gateway_ip: str | None = None

    def to_spec(self) -> NetworkSpec:
        try:
            subnet = ipaddress.IPv4Network(self.subnet) if self.subnet else None
        except ValueError as exc:
            raise ApiException(422, "net.bad_subnet", str(exc)) from exc
        dhcp = DhcpRange(self.dhcp.start, self.dhcp.end) if self.dhcp else None
        return NetworkSpec(
            self.kind,
            subnet,
            self.host_adapter,
            dhcp,
            self.host_ip or None,
            self.gateway,
            self.gateway_ip if self.gateway == "custom" else None,
        )


class NetworkUpdate(NetworkSettings):
    # Asked after the confirmation: stop the running VMs that use the network.
    stop_vms: Literal["shutdown", "poweroff"] | None = None


class PortForward(BaseModel):
    """A NAT port forwarding rule, written by the administrator; the helper checks it."""

    proto: Literal["tcp", "udp"]
    host_address: str = "127.0.0.1"
    host_port: int
    vm_ip: str
    vm_port: int
    description: str = ""


class PortForwards(BaseModel):
    rules: list[PortForward]


class PortsInUse(BaseModel):
    tcp: list[int]
    udp: list[int]


class UpdatePlan(BaseModel):
    restart: bool
    running: list[str]


class NetworkCreate(NetworkSettings):
    name: str | None = None
    number: int | None = Field(default=None, ge=1, le=MAX_NUMBER)
    autostart: bool = True


class Reservation(BaseModel):
    """An address the DHCP server always gives to the same card."""

    mac: str = Field(max_length=17)
    ip: str = Field(max_length=15)
    name: str = Field(default="", max_length=63)


class Reservations(BaseModel):
    reservations: list[Reservation] = Field(max_length=1000)


class Plug(BaseModel):
    network: str
    mac: str
    connected: bool


class MappedVm(BaseModel):
    uuid: str
    name: str
    state: str
    plugs: list[Plug]


class NetworkMap(BaseModel):
    networks: list[Network]
    vms: list[MappedVm]


class NetworkRename(BaseModel):
    name: str


class NetworkState(BaseModel):
    active: bool | None = None
    autostart: bool | None = None


class Suggestion(BaseModel):
    name: str
    number: int
    subnet: str
    dhcp: Dhcp


class NetworkExport(BaseModel):
    format: Literal["kvm-studio-networks"] = "kvm-studio-networks"
    version: Literal[1] = 1
    networks: list[NetworkCreate]


class ImportReport(BaseModel):
    created: list[str]
    skipped: list[str]


def _model(info: NetworkInfo) -> Network:
    return Network(
        name=info.name,
        kind=info.kind,
        forward_mode=info.forward_mode,
        bridge=info.bridge,
        managed=info.managed,
        active=info.active,
        autostart=info.autostart,
        persistent=info.persistent,
        subnet=info.subnet,
        host_ip=info.host_ip,
        dhcp=Dhcp(start=info.dhcp.start, end=info.dhcp.end) if info.dhcp else None,
        gateway=info.gateway,
        gateway_ip=info.gateway_ip,
        interface=info.interface,
    )


@router.get("")
async def list_all(ctx: Context) -> list[Network]:
    return [_model(n) for n in await run_in_threadpool(ctx.backend.networks.all)]


@router.get("/suggestion")
async def suggestion(ctx: Context) -> Suggestion:
    """Free kvmnet number and subnet for the "Add network" button."""

    def run() -> Suggestion:
        number = ctx.backend.networks.free_number()
        subnet = ctx.backend.networks.free_subnet(100 + number)
        dhcp = default_dhcp(subnet)
        return Suggestion(
            name=f"{BRIDGE_PREFIX}{number}",
            number=number,
            subnet=str(subnet),
            dhcp=Dhcp(start=dhcp.start, end=dhcp.end),
        )

    return await run_in_threadpool(run)


@router.get("/map")
async def network_map(ctx: Context) -> NetworkMap:
    """Which VMs are on which network."""
    networks, vms = await run_in_threadpool(maps.network_map, ctx.backend)
    return NetworkMap(
        networks=[_model(n) for n in networks],
        vms=[MappedVm.model_validate(v, from_attributes=True) for v in vms],
    )


class DiagnosisRequest(BaseModel):
    # Another computer to reach, by its name or its address; empty: none.
    host: str = Field(default="", max_length=253)
    port: int | None = Field(default=None, ge=1, le=65535)


class Finding(BaseModel):
    part: net_check.Part
    status: net_check.Status
    code: str
    about: str
    detail: str


@router.post("/diagnosis")
def diagnose(ctx: Context, body: DiagnosisRequest) -> list[Finding]:
    """Looks at the network of this computer and of the VMs; changes nothing."""
    found = net_check.diagnose(ctx.backend, body.host, body.port)
    return [Finding.model_validate(f, from_attributes=True) for f in found]


@router.get("/{name}/reservations")
async def reservations(ctx: Context, name: str) -> Reservations:
    found = await run_in_threadpool(ctx.backend.networks.reservations, name)
    rows = [Reservation.model_validate(r, from_attributes=True) for r in found]
    return Reservations(reservations=rows)


@router.put("/{name}/reservations", status_code=204)
async def set_reservations(ctx: Context, name: str, body: Reservations) -> Response:
    wanted = [model.Reservation(r.mac, r.ip, r.name) for r in body.reservations]
    await run_in_threadpool(ctx.backend.networks.set_reservations, name, wanted)
    return Response(status_code=204)


@router.post("", status_code=201)
async def create(ctx: Context, body: NetworkCreate) -> Network:
    def run() -> Network:
        number = body.number or ctx.backend.networks.free_number()
        name = body.name or f"{BRIDGE_PREFIX}{number}"
        ctx.backend.networks.create(name, number, body.to_spec(), autostart=body.autostart)
        return next(_model(n) for n in ctx.backend.networks.all() if n.name == name)

    return await run_in_threadpool(run)


@router.post("/{name}/plan")
async def plan(ctx: Context, name: str, body: NetworkSettings) -> UpdatePlan:
    """Whether these settings restart the network, and which running VMs use it."""
    found = await run_in_threadpool(ctx.backend.networks.plan_update, name, body.to_spec())
    return UpdatePlan(restart=found.restart, running=list(found.running))


@router.put("/{name}", status_code=204)
async def update(ctx: Context, name: str, body: NetworkUpdate) -> Response:
    await run_in_threadpool(
        lambda: ctx.backend.networks.update(name, body.to_spec(), stop_vms=body.stop_vms)
    )
    return Response(status_code=204)


@router.get("/host/cards")
def host_cards(ctx: Context) -> list[HostCard]:
    """Cards of this computer a bridged network can join, the usual one first."""
    return [
        HostCard(
            name=c.name,
            description=c.description,
            wireless=c.wireless,
            connected=c.connected,
            default=c.default,
        )
        for c in ctx.backend.networks.host_cards()
    ]


@router.put("/{name}/bridged", status_code=204)
def set_bridged(ctx: Context, name: str, body: BridgedNetwork) -> Response:
    """Make the bridged network, or have it join another card."""
    ctx.backend.networks.set_bridged(name, body.interface)
    return Response(status_code=204)


@router.post("/{name}/rename", status_code=204)
async def rename(ctx: Context, name: str, body: NetworkRename) -> Response:
    await run_in_threadpool(ctx.backend.networks.rename, name, body.name)
    return Response(status_code=204)


@router.patch("/{name}", status_code=204)
async def set_state(ctx: Context, name: str, body: NetworkState) -> Response:
    await run_in_threadpool(
        lambda: ctx.backend.networks.set_state(name, active=body.active, autostart=body.autostart)
    )
    return Response(status_code=204)


@router.delete("/{name}", status_code=204)
async def delete(ctx: Context, name: str) -> Response:
    await run_in_threadpool(ctx.backend.networks.delete, name)
    # Its port forwarding rules go with it (the helper asks for the password).
    try:
        if await run_in_threadpool(_forwards, ctx, name):
            await run_in_threadpool(ctx.backend.networks.set_port_forwards, name, [])
    except BackendError:
        pass  # no helper: nothing was forwarded through it
    return Response(status_code=204)


def _forwards(ctx: Context, name: str) -> list[dict[str, object]]:
    return list(ctx.backend.networks.port_forwards().get(name, []))


@router.get("/{name}/forwards")
async def forwards(ctx: Context, name: str) -> PortForwards:
    rules = await run_in_threadpool(_forwards, ctx, name)
    return PortForwards(rules=[PortForward.model_validate(r) for r in rules])


@router.put("/{name}/forwards")
async def set_forwards(ctx: Context, name: str, body: PortForwards) -> PortForwards:
    """Root operation: the helper checks every rule and asks for the password."""
    rules = [r.model_dump() for r in body.rules]
    await run_in_threadpool(ctx.backend.networks.set_port_forwards, name, rules)
    return await forwards(ctx, name)


@router.get("/host/ports-in-use")
async def ports_in_use(ctx: Context) -> PortsInUse:
    """Ports something on the host already listens on (shown as information only)."""
    return PortsInUse(**await run_in_threadpool(ctx.backend.platform.listening_ports))


@router.post("/defaults")
async def defaults(ctx: Context) -> list[str]:
    return await run_in_threadpool(ctx.backend.networks.restore_defaults)


@router.get("/export")
async def export(ctx: Context) -> NetworkExport:
    networks = await run_in_threadpool(ctx.backend.networks.all)
    exported = []
    for n in networks:
        if n.kind == "other" or n.kind == "bridged" or not n.managed or n.bridge is None:
            continue
        exported.append(
            NetworkCreate(
                name=n.name,
                number=int(n.bridge.removeprefix(BRIDGE_PREFIX)),
                kind=n.kind,
                subnet=n.subnet,
                host_adapter=n.host_ip is not None,
                dhcp=Dhcp(start=n.dhcp.start, end=n.dhcp.end) if n.dhcp else None,
                autostart=n.autostart,
            )
        )
    return NetworkExport(networks=exported)


@router.post("/import")
async def import_networks(ctx: Context, body: NetworkExport) -> ImportReport:
    """Create the networks of an export that do not exist yet; nothing is overwritten."""

    def run() -> ImportReport:
        report = ImportReport(created=[], skipped=[])
        for item in body.networks:
            existing = {n.name for n in ctx.backend.networks.all()}
            number = item.number or ctx.backend.networks.free_number()
            name = item.name or f"{BRIDGE_PREFIX}{number}"
            if name in existing:
                report.skipped.append(name)
                continue
            try:
                ctx.backend.networks.create(name, number, item.to_spec(), autostart=item.autostart)
            except BackendError:
                report.skipped.append(name)
            else:
                report.created.append(name)
        return report

    return await run_in_threadpool(run)
