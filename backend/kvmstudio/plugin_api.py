"""What a plugin may use (F-134). See docs/PLUGINS.md.

Only what is in this module is promised to stay: the rest of KVM Studio may
change with any version. A plugin says which version of it it was written for.
"""

from __future__ import annotations

import ssl
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

VERSION = 1

VmState = Literal["running", "paused", "shutoff", "suspended", "unknown"]
Action = Literal["start", "shutdown", "reboot", "poweroff", "reset", "pause", "resume", "suspend"]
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
