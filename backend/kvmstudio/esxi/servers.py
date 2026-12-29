"""The ESXi hosts and vCenter servers the user connected to."""

from __future__ import annotations

from ..errors import ApiException
from ..pve.servers import Connections, Server
from .client import EsxiClient
from .vcenter import VcenterClient


class EsxiServers(Connections[EsxiClient]):
    FILE = "esxi.json"
    ID_PREFIX = "esxi-"

    def _open(
        self, host: str, port: int, username: str, secret: str, certificate: str | None
    ) -> EsxiClient:
        client = EsxiClient(host, port, username, secret, certificate)
        if client.api_type() == "VirtualCenter":
            return VcenterClient(host, port, username, secret, certificate)
        return client

    def _kept(self, server: Server, client: EsxiClient) -> Server:
        members: dict[str, list[str]] = {}
        if client.vcenter:
            members = {place.node: [place.node] for place in client.places()}
        return server.model_copy(update={"vcenter": client.vcenter, "members": members})

    def _username(self, name: str) -> str:
        name = name.strip()
        if not name or len(name) > 128 or not name.isprintable():
            raise ApiException(422, "pve.bad_username", f"invalid user name: {name}")
        return name
