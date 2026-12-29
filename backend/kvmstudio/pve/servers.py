"""The servers the user connected to, and the sessions open now.

servers.json keeps where a server is, who signs in and which certificate and
SSH key were accepted. Passwords and token secrets are never written: they are
asked at each connection and stay in memory until it is closed.
"""

from __future__ import annotations

import re
import secrets
import threading
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Generic, Protocol, TypeVar

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from ..config import config_dir
from ..errors import ApiException
from ..private_files import write_private
from . import client as api

# Of the ids of the Datacenter Managers and their servers.
MANAGED_PREFIX = "pdm-"
_HOST_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$|^[0-9A-Fa-f:]{2,45}$")


class Server(BaseModel):
    id: str
    host: str
    port: int = Field(default=api.DEFAULT_PORT, ge=1, le=65535)
    username: str
    # PEM of the certificate the user accepted; None: signed by a known authority.
    certificate: str | None = None
    # Address -> SSH host key accepted, "ssh-ed25519 AAAA...".
    ssh_keys: dict[str, str] = Field(default_factory=dict)
    # Its password is in the keyring of the system.
    saved: bool = False
    # How the person calls it; empty: by its address.
    name: str = ""
    # It manages several ESXi hosts.
    vcenter: bool = False
    # What a manager answered last: its servers, with their addresses.
    members: dict[str, list[str]] = Field(default_factory=dict)


_LIST = TypeAdapter(list[Server])


class Session(Protocol):
    """Someone signed in to a server."""

    def login(self, otp: str | None = None) -> None: ...


def check_host(host: str) -> str:
    host = host.strip().strip("[]")
    if not _HOST_RE.match(host):
        raise ApiException(422, "pve.bad_host", f"invalid server name: {host}")
    return host


C = TypeVar("C", bound=Session)


class Connections(ABC, Generic[C]):
    """The servers of one kind."""

    FILE: str
    ID_PREFIX = ""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, C] = {}

    @abstractmethod
    def _open(
        self, host: str, port: int, username: str, secret: str, certificate: str | None
    ) -> C: ...

    @abstractmethod
    def _username(self, name: str) -> str:
        """The full name of a user, or an ApiException."""

    def _kept(self, server: Server, client: C) -> Server:
        """What to remember of a server, once signed in."""
        del client
        return server

    def _certificate(self, host: str, port: int, certificate: str | None) -> str | None:
        """None when the server is trusted, else the certificate it shows."""
        return api.check_certificate(host, port, certificate)

    def path(self) -> Path:
        return config_dir() / self.FILE

    def all(self) -> list[Server]:
        try:
            return _LIST.validate_json(self.path().read_bytes())
        except FileNotFoundError:
            return []
        except (OSError, ValidationError) as exc:
            raise ApiException(500, "pve.servers_file", f"{self.path()}: {exc}") from exc

    def _save(self, servers: list[Server]) -> None:
        write_private(self.path(), _LIST.dump_json(servers, indent=2) + b"\n")

    def server(self, server_id: str) -> Server:
        for server in self.all():
            if server.id == server_id:
                return server
        raise ApiException(404, "pve.no_server", f"no server {server_id}")

    def known(self, host: str, port: int, username: str) -> Server | None:
        key = check_host(host), port, self._username(username)
        return next((s for s in self.all() if (s.host, s.port, s.username) == key), None)

    def connected(self, server_id: str) -> bool:
        return server_id in self._sessions

    def client(self, server_id: str) -> C:
        client = self._sessions.get(server_id)
        if client is None:
            self.server(server_id)
            raise ApiException(409, "pve.signed_out", "Not connected to this server")
        return client

    def connect(
        self,
        host: str,
        port: int,
        username: str,
        secret: str,
        *,
        otp: str | None = None,
        accepted: str | None = None,
        instead: str | None = None,
    ) -> Server:
        """Sign in, and remember the server.

        instead: the server of the list this account takes the place of the one of.

        accepted: fingerprint of the certificate the user was shown and agreed
        to. Without it a certificate nobody vouches for ends the attempt before
        the password leaves this computer.
        """
        host, username = check_host(host), self._username(username)
        known = self.known(host, port, username)
        if instead is not None and (known is None or known.id != instead):
            if known is not None:
                raise ApiException(409, "pve.already_listed", f"{username} @ {host}")
            known = self.server(instead)
            if (known.host, known.port) != (host, port):
                raise ApiException(422, "pve.bad_value", f"{host} is not {known.host}")
        certificate = known.certificate if known else None
        shown = self._certificate(host, port, certificate)
        if shown is not None:
            print_ = api.fingerprint(shown)
            if accepted != print_:
                changed = certificate is not None
                code = "pve.certificate_changed" if changed else "pve.unknown_certificate"
                raise ApiException(409, code, print_)
            certificate = shown
        client = self._open(host, port, username, secret, certificate)
        client.login(otp)
        with self._lock:
            servers = self.all()
            server = Server(
                id=known.id if known else self.ID_PREFIX + secrets.token_hex(6),
                host=host,
                port=port,
                username=username,
                certificate=certificate,
                ssh_keys=known.ssh_keys if known else {},
                saved=known.saved if known else False,
                name=known.name if known else "",
                members=known.members if known else {},
            )
            server = self._kept(server, client)
            # In its place: signing in again does not move it in the list.
            at = next((i for i, s in enumerate(servers) if s.id == server.id), len(servers))
            servers[at : at + 1] = [server]
            self._save(servers)
            self._sessions[server.id] = client
        return server

    def _update(self, id_: str, **values: object) -> None:
        with self._lock:
            self._save([s.model_copy(update=values) if s.id == id_ else s for s in self.all()])

    def keep_members(self, id_: str, members: dict[str, list[str]]) -> None:
        """Shown again while the manager does not answer."""
        if self.server(id_).members != members:
            self._update(id_, members=members)

    def mark_saved(self, id_: str, saved: bool) -> None:
        self._update(id_, saved=saved)

    def rename(self, id_: str, name: str) -> None:
        self.server(id_)
        self._update(id_, name=name)

    def disconnect(self, server_id: str) -> None:
        with self._lock:
            self._sessions.pop(server_id, None)

    def forget(self, server_id: str) -> None:
        with self._lock:
            self.server(server_id)
            self._sessions.pop(server_id, None)
            self._save([s for s in self.all() if s.id != server_id])

    def accept_ssh_key(self, server_id: str, address: str, key: str) -> None:
        with self._lock:
            servers = self.all()
            for server in servers:
                if server.id == server_id:
                    server.ssh_keys[address] = key
            self._save(servers)


class Managed(Protocol):
    """What gives the servers of a Datacenter Manager (pdm.PdmServers)."""

    def client_of(self, server_id: str) -> api.PveClient: ...


class Servers(Connections[api.PveClient]):
    """The Proxmox VE servers: signed in to, or reached through a manager."""

    FILE = "servers.json"

    def __init__(self, managed: Managed | None = None) -> None:
        super().__init__()
        self._managed = managed

    def client(self, server_id: str) -> api.PveClient:
        if self._managed is not None and server_id.startswith(MANAGED_PREFIX):
            return self._managed.client_of(server_id)
        return super().client(server_id)

    def _open(
        self, host: str, port: int, username: str, secret: str, certificate: str | None
    ) -> api.PveClient:
        return api.PveClient(host, port, username, secret, certificate)

    def _username(self, name: str) -> str:
        return api.full_username(name)
