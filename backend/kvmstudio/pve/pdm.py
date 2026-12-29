"""Proxmox Datacenter Manager: the Proxmox VE servers it knows, each as if signed in to it.

It hands most of their calls on under other paths. Here the paths of a server are
turned into its own, so the rest needs to know nothing of it; what it does not
hand on is refused with a message that says so.
"""

from __future__ import annotations

import contextlib
import copy
import http.client
import re
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

from ..errors import ApiException
from ..services.tasks import Task
from .client import Params, PveClient, full_username
from .servers import MANAGED_PREFIX, Connections

DEFAULT_PORT = 8443
_COOKIE = "__Host-PDMAuthCookie"
_REMOTE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,63}")
_VM = re.compile(r"/nodes/([^/?]+)/(qemu|lxc)/(\d+)(/[^?]*)?(\?.*)?")
_LIST = re.compile(r"/nodes/([^/]+)/(qemu|lxc)")
_TASK = re.compile(r"/nodes/([^/]+)/tasks(/.*)?")
_NODE = re.compile(
    r"/nodes/([^/?]+)/(storage|status|network|capabilities/qemu/cpu|termproxy|vncwebsocket)(\?.*)?"
)
_CLUSTER = {
    "/nodes": "/nodes",
    "/cluster/nextid": "/cluster-nextid",
    "/cluster/status": "/cluster-status",
    "/cluster/options": "/options",
    "/cluster/resources": "/resources",
}
# What it does with a VM, and how each is called there.
_VM_CALLS = re.compile(
    r"GET (/config|/pending|/status/current|/snapshot|/migrate|/vncwebsocket)"
    r"|PUT (/config|/snapshot/[^/]+/config)"
    r"|POST (/status/\w+|/snapshot|/snapshot/[^/]+/rollback|/migrate|/remote_migrate"
    r"|/vncproxy|/termproxy)"
    r"|DELETE /snapshot/[^/]+"
)
# These know the VM alone.
_WITHOUT_NODE = ("/vncproxy", "/termproxy", "/vncwebsocket")
_UPID = re.compile(r"^pve:([^!]+)!(UPID:.*)$", re.S)
# How long the list of its servers is believed.
_FRESH_S = 20.0


def _address(node: str) -> str:
    """ "pve.lan:8006,fingerprint=...": without the port."""
    host = node.partition(",")[0].removeprefix("hostname=")
    if host.startswith("["):
        return host[1:].partition("]")[0]
    return host.partition(":")[0] if host.count(":") == 1 else host


def _plain(value: Any) -> Any:
    """As a server says it: yes is 1, and a task has no other prefix than its own."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, str):
        found = _UPID.match(value)
        return found[2] if found else value
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    return [_plain(v) for v in value] if isinstance(value, list) else value


class PdmClient(PveClient):
    """Someone signed in to a Datacenter Manager; on(name) is one of its servers."""

    def __init__(
        self, host: str, port: int, username: str, secret: str, certificate: str | None
    ) -> None:
        super().__init__(host, port, username, secret, certificate)
        self._given = threading.local()
        self._known: tuple[float, dict[str, list[str]]] = (0.0, {})

    def _heard(self, response: http.client.HTTPResponse) -> None:
        for name, value in response.getheaders():
            if name.lower() == "set-cookie" and value.startswith(f"{_COOKIE}="):
                self._given.ticket = unquote(value.partition("=")[2].partition(";")[0])

    def _sign_in(self, form: Params) -> dict[str, Any]:
        self._given.ticket = ""
        try:
            answer = self._call("POST", "/access/ticket", form, {})
        except ApiException as exc:
            if exc.code == "pve.signed_out":
                raise ApiException(403, "pve.login_failed", exc.detail) from exc
            raise
        # The ticket itself only comes as a cookie; in the answer, it waits for a code.
        half = str((answer or {}).get("ticket") or "")
        ticket = half or self._given.ticket
        if not ticket:
            raise ApiException(502, "pve.bad_answer", "no ticket in the answer")
        return {**answer, "ticket": ticket, "NeedTFA": "!tfa!" in half}

    def headers(self) -> dict[str, str]:
        headers = super().headers()
        if self.is_token:
            headers["Authorization"] = f"PDMAPIToken={self.username}:{self.secret}"
        elif "Cookie" in headers:
            headers["Cookie"] = f"{_COOKIE}={quote(self._ticket or '', safe='')}"
        return headers

    def remotes(self) -> dict[str, list[str]]:
        """Its Proxmox VE servers, with the addresses of their nodes."""
        since, found = self._known
        if not since or time.monotonic() - since > _FRESH_S:
            rows = self.get("/remotes/remote") or []
            found = {
                str(r["id"]): [_address(str(n)) for n in r.get("nodes") or []]
                for r in sorted(rows, key=lambda r: str(r["id"]))
                if r.get("type") == "pve"
            }
            self._known = time.monotonic(), found
        return found

    def on(self, remote: str) -> PdmRemote:
        if not _REMOTE.fullmatch(remote):
            raise ApiException(404, "pve.no_server", remote)
        return PdmRemote(self, remote)


class PdmRemote(PveClient):
    """One of its servers, with the calls of PveClient."""

    direct = False

    def __init__(self, manager: PdmClient, remote: str) -> None:
        self.__dict__.update(copy.copy(manager).__dict__)
        self.manager, self.remote = manager, remote
        # Nobody signs in to the server itself: neither SSH nor what goes with it.
        self.username = self.secret = ""

    def headers(self) -> dict[str, str]:
        return self.manager.headers()

    def path(self, method: str, path: str) -> tuple[str, dict[str, str]]:
        """Where a path of the server is there, and what goes with it."""
        base = f"/pve/remotes/{self.remote}"
        if path in _CLUSTER and method == "GET":
            return base + _CLUSTER[path], {}
        if found := _VM.fullmatch(path):
            node, kind, vmid, rest, query = found[1], found[2], found[3], found[4] or "", found[5]
            if _VM_CALLS.fullmatch(f"{method} {rest}"):
                there = rest.replace("/status/current", "/status").replace("/status/", "/", 1)
                there = there.replace("/remote_migrate", "/remote-migrate")
                alone = rest in _WITHOUT_NODE
                return f"{base}/{kind}/{vmid}{there}{query or ''}", {} if alone else {"node": node}
        if (found := _TASK.fullmatch(path)) and method in ("GET", "DELETE"):
            if not found[2]:
                return f"{base}/tasks", {"node": found[1]}
            upid, _, rest = found[2][1:].partition("/")
            upid = quote(f"pve:{self.remote}!{unquote(upid)}", safe="")
            return f"{base}/tasks/{upid}{'/' if rest else ''}{rest}", {}
        if (found := _NODE.fullmatch(path)) and (
            method == ("POST" if found[2] == "termproxy" else "GET") or found[2] == "status"
        ):
            return f"{base}{path}", {}
        raise ApiException(409, "pdm.not_offered", f"{method} {path}")

    def _signed_call(self, method: str, path: str, params: Params) -> dict[str, Any]:
        if method == "GET" and (found := _LIST.fullmatch(path)):
            return {"data": self._vms(found[1], found[2])}
        there, more = self.path(method, path)
        params = {**params, **more}
        if there.endswith("/network") and "type" in params:
            params["interface-type"] = params.pop("type")
        if there.endswith("/resources"):
            params = {"kind": params.get("type", "vm")}
        elif there.endswith("/config") and method == "GET":
            params["state"] = "active" if params.pop("current", None) else "pending"
        elif there.endswith("/tasks"):
            params = more
        elif there.endswith("/vncproxy"):
            params = {"websocket": 1}
        elif there.endswith("/migrate") and "targetstorage" in params:
            params["target-storage"] = f"{params.pop('targetstorage')}"
        return {k: _plain(v) for k, v in self.manager._signed_call(method, there, params).items()}

    def _vms(self, node: str, kind: str) -> list[dict[str, Any]]:
        """The list of a node does not tell the templates; the one of the server is late."""
        there = f"/pve/remotes/{self.remote}/{kind}"
        rows = self.manager._signed_call("GET", there, {"node": node}).get("data") or []
        known = self.get("/cluster/resources", type="vm") if rows else []
        templates = {row["vmid"] for row in known or [] if row.get("template")}
        return [{**_plain(row), "template": int(row["vmid"] in templates)} for row in rows]

    def upload(
        self,
        path: str,
        fields: Params,
        file: Path,
        on_sent: Callable[[int], None],
        name: str | None = None,
    ) -> Any:
        raise ApiException(409, "pdm.not_offered", path)

    def screen(self, path: str) -> str:
        """The address of a console, asked for with the path a server has it at."""
        return self.path("GET", path)[0]


def move(
    source: PveClient,
    vmid: int,
    target: PveClient,
    task: Task,
    *,
    storage: str,
    bridge: str,
    keep: bool,
) -> dict[str, Any]:
    """A VM to another server of the same manager, without stopping if it runs."""
    from . import node as nodes
    from . import vms

    if (
        not isinstance(source, PdmRemote)
        or not isinstance(target, PdmRemote)
        or source.manager is not target.manager
    ):
        raise ApiException(409, "pdm.not_together", "Not two servers of the same manager")
    vm = vms.find(source, vmid)
    there = int(target.get("/cluster/nextid"))
    # Twice the same server under two names: the number is taken all the same.
    form: Params = {
        "target": target.remote,
        "target-storage": vms.check_id(storage),
        "target-bridge": vms.check_id(bridge),
        "target-vmid": there,
        "online": int(vm.state == "running"),
        "delete": int(not keep),
    }
    upid = source.post(f"{vms.path_of(vm)}/remote_migrate", form)
    nodes.follow(source, upid, task, vm.name)
    return {"vmid": there, "name": vm.name}


def split(server_id: str) -> tuple[str, str]:
    """ "pdm-0a1b.name": a server that a manager knows; the name is empty for itself."""
    manager, _, remote = server_id.partition(".")
    return manager, remote


class PdmServers(Connections[PdmClient]):
    FILE = "pdm.json"
    ID_PREFIX = MANAGED_PREFIX

    def _open(
        self, host: str, port: int, username: str, secret: str, certificate: str | None
    ) -> PdmClient:
        return PdmClient(host, port, username, secret, certificate)

    def _username(self, name: str) -> str:
        return full_username(name)

    def client_of(self, server_id: str) -> PveClient:
        manager, remote = split(server_id)
        return self.client(manager).on(remote)

    def remotes(self) -> Iterator[tuple[str, str, list[str]]]:
        """Id of each manager, name of each of its servers, and where that one answers.

        Those it had last, when it does not answer or nobody signed in to it.
        """
        for server in self.all():
            members = server.members
            if self.connected(server.id):
                with contextlib.suppress(ApiException):
                    members = self.client(server.id).remotes()
                    self.keep_members(server.id, members)
            for name, addresses in members.items():
                yield server.id, name, addresses
