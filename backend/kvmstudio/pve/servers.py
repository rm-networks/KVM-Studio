"""The servers the user connected to, and the sessions open now.

servers.json keeps where a server is, who signs in and which certificate and
SSH key were accepted. Passwords and token secrets are never written: they are
asked at each connection and stay in memory until it is closed.
"""

from __future__ import annotations

import os
import re
import secrets
import threading
from pathlib import Path

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from ..config import config_dir
from ..errors import ApiException
from . import client as api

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


_LIST = TypeAdapter(list[Server])


def servers_path() -> Path:
    return config_dir() / "servers.json"


def check_host(host: str) -> str:
    host = host.strip().strip("[]")
    if not _HOST_RE.match(host):
        raise ApiException(422, "pve.bad_host", f"invalid server name: {host}")
    return host


class Servers:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, api.PveClient] = {}

    def all(self) -> list[Server]:
        try:
            return _LIST.validate_json(servers_path().read_bytes())
        except FileNotFoundError:
            return []
        except (OSError, ValidationError) as exc:
            raise ApiException(500, "pve.servers_file", f"{servers_path()}: {exc}") from exc

    def _save(self, servers: list[Server]) -> None:
        path = servers_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(_LIST.dump_json(servers, indent=2) + b"\n")
        os.replace(tmp, path)

    def server(self, server_id: str) -> Server:
        for server in self.all():
            if server.id == server_id:
                return server
        raise ApiException(404, "pve.no_server", f"no server {server_id}")

    def connected(self, server_id: str) -> bool:
        return server_id in self._sessions

    def client(self, server_id: str) -> api.PveClient:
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
    ) -> Server:
        """Sign in, and remember the server.

        accepted: fingerprint of the certificate the user was shown and agreed
        to. Without it a certificate nobody vouches for ends the attempt before
        the password leaves this computer.
        """
        host, username = check_host(host), api.full_username(username)
        known = next(
            (s for s in self.all() if (s.host, s.port, s.username) == (host, port, username)), None
        )
        certificate = known.certificate if known else None
        shown = api.check_certificate(host, port, certificate)
        if shown is not None:
            print_ = api.fingerprint(shown)
            if accepted != print_:
                changed = certificate is not None
                code = "pve.certificate_changed" if changed else "pve.unknown_certificate"
                raise ApiException(409, code, print_)
            certificate = shown
        client = api.PveClient(host, port, username, secret, certificate)
        client.login(otp)
        with self._lock:
            servers = self.all()
            server = Server(
                id=known.id if known else secrets.token_hex(6),
                host=host,
                port=port,
                username=username,
                certificate=certificate,
                ssh_keys=known.ssh_keys if known else {},
            )
            self._save([s for s in servers if s.id != server.id] + [server])
            self._sessions[server.id] = client
        return server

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
