"""What a plugin may use (F-134). See docs/PLUGINS.md.

Only what is in this module is promised to stay: the rest of KVM Studio may
change with any version. A plugin says which version of it it was written for.
"""

from __future__ import annotations

import ssl
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

VERSION = 2
# Those written for an older one still work.
SUPPORTED = (1, 2)

VmState = Literal["running", "paused", "shutoff", "suspended", "unknown"]
Action = Literal["start", "shutdown", "reboot", "poweroff", "reset", "pause", "resume", "suspend"]
ServerKind = Literal["proxmox", "esxi", "plugin"]
ServerState = Literal["connected", "disconnected", "unreachable"]
ProblemStatus = Literal["ok", "info", "warn", "fail"]


class PluginError(Exception):
    """Raise it with a sentence the person can act on: it is shown as it is."""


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

    def __init__(self) -> None:
        self.server_type: ServerType | None = None
        self.checks: list[Callable[[], Sequence[Problem]]] = []
        self.actions: list[tuple[str, Callable[[LocalVm], str]]] = []
        self.server_actions: list[ServerAction] = []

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
