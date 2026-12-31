"""What a plugin may use (F-134). See docs/PLUGINS.md.

Only what is in this module is promised to stay: the rest of KVM Studio may
change with any version. A plugin says which version of it it was written for.
"""

from __future__ import annotations

import ipaddress
import ssl
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Literal, Protocol

VERSION = 4
# Those written for an older one still work.
SUPPORTED = (1, 2, 3, 4)

VmState = Literal["running", "paused", "shutoff", "suspended", "unknown"]
Action = Literal["start", "shutdown", "reboot", "poweroff", "reset", "pause", "resume", "suspend"]
ServerKind = Literal["proxmox", "esxi", "plugin"]
ServerState = Literal["connected", "disconnected", "unreachable"]
WindowPlace = Literal["app", "vm", "server", "server_vm"]
ProblemStatus = Literal["ok", "info", "warn", "fail"]


class PluginError(Exception):
    """Raise it with a sentence the person can act on: it is shown as it is."""


@dataclass(frozen=True, slots=True)
class Address:
    ip: str
    prefix: int

    @property
    def mask(self) -> str:
        """The prefix as IPv4 writes it, 255.255.255.0; empty for an IPv6 address."""
        network = ipaddress.ip_network(f"{self.ip}/{self.prefix}", strict=False)
        return str(network.netmask) if network.version == 4 else ""


@dataclass(frozen=True, slots=True)
class Interface:
    """A network interface as the guest sees it, loopback left out."""

    # Empty when the server does not tell how the guest calls it.
    name: str
    mac: str
    addresses: tuple[Address, ...] = ()


@dataclass(frozen=True, slots=True)
class GuestDisk:
    """A file system the guest has mounted. Sizes in bytes, None when not told."""

    mount: str
    device: str = ""
    file_system: str = ""
    size: int | None = None
    used: int | None = None


@dataclass(frozen=True, slots=True)
class GuestSystem:
    # "debian", "mswindows"... as the guest calls itself.
    id: str
    name: str
    version: str = ""
    kernel: str = ""
    host_name: str = ""


@dataclass(frozen=True, slots=True)
class Card:
    """A network card given to the VM, whatever its system does with it."""

    mac: str
    network: str
    model: str
    connected: bool


@dataclass(frozen=True, slots=True)
class Drive:
    """A disk or a CD drive given to the VM; an empty drive has no volume."""

    name: str
    device: Literal["disk", "cdrom"]
    bus: str
    volume: str


@dataclass(frozen=True, slots=True)
class Details:
    """What is known of a VM (api = 4).

    None: unknown. An empty tuple: known, and there is none.
    """

    # Its hardware, known whether it runs or not.
    cards: tuple[Card, ...] | None = None
    drives: tuple[Drive, ...] | None = None
    # Whether the guest agent, or the tools of an ESXi guest, answered. What follows needs it.
    agent: bool = False
    system: GuestSystem | None = None
    interfaces: tuple[Interface, ...] | None = None
    gateways: tuple[str, ...] | None = None
    dns: tuple[str, ...] | None = None
    disks: tuple[GuestDisk, ...] | None = None


def _nothing_known() -> Details:
    return Details()


@dataclass(frozen=True, slots=True)
class Vm:
    """A VM of a server."""

    # The name the server gives it: anything that does not change.
    id: str
    name: str
    state: VmState = "unknown"
    vcpus: int = 0
    memory_mib: int = 0
    # The host it is on, when the server is a cluster.
    node: str = ""
    # Asks the server and the guest again at each call; changes nothing (api = 4).
    details: Callable[[], Details] = field(default=_nothing_known, repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class Login:
    """Who signs in, and where. The password is not to be kept in a file."""

    host: str
    port: int
    username: str
    password: str = field(repr=False)
    # Checks the certificate the person accepted: to be given to every
    # connection. None for a server type that does not use TLS.
    tls: ssl.SSLContext | None = None


class Session(Protocol):
    """Someone signed in to a server. Its methods run in threads, several at a time."""

    def vms(self) -> Sequence[Vm]: ...

    def power(self, vm: str, action: Action) -> None: ...


@dataclass(frozen=True, slots=True)
class Problem:
    """What a check has to say: a sentence, and what to do about it."""

    status: ProblemStatus
    text: str
    hint: str = ""


@dataclass(frozen=True, slots=True)
class LocalVm:
    """A VM of this computer an action was asked for."""

    uuid: str
    name: str
    state: str
    # Runs a program in its guest, through the agent: exit code and output.
    run: Callable[[Sequence[str]], tuple[int, str]] = field(repr=False)
    # Its hardware, and what its agent says of the guest (api = 4); changes nothing.
    details: Callable[[], Details] = field(default=_nothing_known, repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class Server:
    """A server of the list an action was asked for."""

    id: str
    # How the person calls it, or its address.
    name: str
    host: str
    port: int
    username: str
    kind: ServerKind
    # disconnected: nobody is signed in. unreachable: signed in, but it stopped answering.
    state: ServerState
    # Proxmox VE, connected: request("GET", "/nodes") asks its API as the person signed in.
    request: Callable[..., Any] | None = field(default=None, repr=False)
    # A server of the type this very plugin brings, connected: what connect() returned.
    session: Session | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class ServerAction:
    """An entry of the menu of servers, or of their VMs, and where it is offered."""

    name: str
    on: Literal["server", "vm"]
    run: Callable[..., str | None]
    kinds: tuple[ServerKind, ...]
    servers: tuple[str, ...]
    states: tuple[str, ...]
    confirm: str
    button: bool

    def offered(self, server: Server, vm: Vm | None) -> bool:
        if (self.on == "vm") != (vm is not None):
            return False
        if self.kinds and server.kind not in self.kinds:
            return False
        if self.servers and not {server.host, server.name} & set(self.servers):
            return False
        return not self.states or (vm.state if vm else server.state) in self.states


@dataclass(frozen=True, slots=True)
class Place:
    """What a window was opened on: nothing, a VM of this computer, a server, or its VM."""

    vm: LocalVm | Vm | None = None
    server: Server | None = None


@dataclass(frozen=True, slots=True)
class Window:
    """A page of the plugin, and where the interface offers to open it."""

    name: str
    page: PurePosixPath
    answer: Callable[[Any, Place], Any] | None
    on: WindowPlace
    menu: str
    button: bool
    width: int
    height: int
    kinds: tuple[ServerKind, ...]
    servers: tuple[str, ...]
    states: tuple[str, ...]

    def offered(self, place: Place) -> bool:
        vm, server = place.vm, place.server
        if self.on != _place_of(place):
            return False
        if server is not None and self.kinds and server.kind not in self.kinds:
            return False
        if server is not None and self.servers and not {server.host, server.name} & {*self.servers}:
            return False
        state = vm.state if vm else server.state if server else ""
        return not self.states or state in self.states


def _place_of(place: Place) -> WindowPlace:
    if place.server is not None:
        return "server_vm" if place.vm else "server"
    return "vm" if place.vm else "app"


@dataclass(frozen=True, slots=True)
class ServerType:
    name: str
    port: int
    connect: Callable[[Login], Session]
    username: str
    actions: tuple[Action, ...]
    tls: bool
    password: bool


class PluginApi:
    """Given to the function register() of a plugin."""

    def __init__(self, data_folder: Path | None = None) -> None:
        self._data_folder = data_folder
        self.server_type: ServerType | None = None
        self.checks: list[Callable[[], Sequence[Problem]]] = []
        self.actions: list[tuple[str, Callable[[LocalVm], str]]] = []
        self.server_actions: list[ServerAction] = []
        self.windows: list[Window] = []

    def data_folder(self) -> Path:
        """Where the plugin keeps its files (api = 3): one that changes its own is turned off."""
        if self._data_folder is None:
            raise PluginError("no folder")
        self._data_folder.mkdir(parents=True, exist_ok=True)
        return self._data_folder

    def set_server_type(
        self,
        name: str,
        port: int,
        connect: Callable[[Login], Session],
        *,
        username: str = "root",
        actions: Sequence[Action] = ("start", "shutdown", "reboot", "poweroff", "reset"),
        tls: bool = True,
        password: bool = True,
    ) -> None:
        """Another kind of hypervisor in File > Connect to Server; one for each plugin.

        connect signs in, or raises PluginError. With tls, the certificate of
        the server was accepted by the person before connect is called.
        """
        self.server_type = ServerType(
            name, port, connect, username, tuple(actions), tls=tls, password=password
        )

    def add_check(self, check: Callable[[], Sequence[Problem]]) -> None:
        """Runs with Help > Diagnostics: it looks, and changes nothing."""
        self.checks.append(check)

    def add_vm_action(self, name: str, action: Callable[[LocalVm], str]) -> None:
        """An entry of the menu of the local VMs; what it returns is shown."""
        self.actions.append((name, action))

    def add_server_action(
        self,
        name: str,
        action: Callable[[Server], str | None],
        *,
        kinds: Sequence[ServerKind] = (),
        servers: Sequence[str] = (),
        states: Sequence[ServerState] = ("connected",),
        confirm: str = "",
        button: bool = False,
    ) -> None:
        """An entry of the menu of the servers (api = 2); what it returns is shown.

        kinds, servers (addresses or names) and states say where it is offered;
        empty: everywhere. confirm: asked before it runs. button: also on the
        page of the server.
        """
        self.server_actions.append(
            ServerAction(
                name,
                "server",
                action,
                tuple(kinds),
                tuple(servers),
                tuple(states),
                confirm,
                button,
            )
        )

    def add_server_vm_action(
        self,
        name: str,
        action: Callable[[Server, Vm], str | None],
        *,
        kinds: Sequence[ServerKind] = (),
        servers: Sequence[str] = (),
        states: Sequence[VmState] = (),
        confirm: str = "",
        button: bool = False,
    ) -> None:
        """The same on the VMs of the servers; states are those of the VM."""
        self.server_actions.append(
            ServerAction(
                name, "vm", action, tuple(kinds), tuple(servers), tuple(states), confirm, button
            )
        )

    def add_window(
        self,
        name: str,
        page: str,
        answer: Callable[[Any, Place], Any] | None = None,
        *,
        on: WindowPlace = "app",
        menu: str = "",
        button: bool = False,
        width: int = 720,
        height: int = 480,
        kinds: Sequence[ServerKind] = (),
        servers: Sequence[str] = (),
        states: Sequence[str] = (),
    ) -> None:
        """A window that shows a page of the plugin: any HTML, CSS and JavaScript (api = 3).

        page: an HTML file of the plugin; what lies beside it is served with it.
        answer(data, place) replies to kvmstudio.call(data) of the page, with
        anything JSON can hold. on: "app" puts it in Tools, or in the menu of the
        name given by menu; "vm", "server" and "server_vm" put it in the menu of
        these. button: also in the toolbar, or on the page of the server.
        kinds, servers and states limit where, as for the actions.
        """
        path = PurePosixPath(page)
        if path.is_absolute() or ".." in path.parts or path.suffix != ".html":
            raise PluginError(f"{page} is not an HTML file of the plugin")
        self.windows.append(
            Window(
                name,
                path,
                answer,
                on,
                menu,
                button,
                min(max(width, 240), 4000),
                min(max(height, 120), 4000),
                tuple(kinds),
                tuple(servers),
                tuple(states),
            )
        )
