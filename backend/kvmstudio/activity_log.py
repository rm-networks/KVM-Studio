"""Writes the requests that change something in the activity log."""

from __future__ import annotations

import json

from starlette.concurrency import run_in_threadpool
from starlette.requests import HTTPConnection
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .backend import BackendError
from .context import get_context
from .services import activity
from .services.plugins import PREFIX

MAX_ERROR_BODY = 64 * 1024


def _target(conn: HTTPConnection, named: dict[str, str]) -> str:
    """The name a person knows what the path designates by."""
    try:
        if uuid := named.get("uuid"):
            return get_context(conn).backend.vms.record(uuid).summary.name
        if server := named.get("server") or named.get("server2"):
            if server.startswith(PREFIX):
                servers = conn.app.state.plugins.servers_of(server)
            elif server.startswith("esxi-"):
                servers = conn.app.state.esxi_servers
            else:
                servers = conn.app.state.pve_servers
            host = str(servers.server(server).host)
            return f"{host}, VM {named['vmid']}" if "vmid" in named else host
        if peer := named.get("peer"):
            return next((str(p.host) for p in conn.app.state.peers.all() if p.id == peer), "")
    except BackendError:
        return ""
    return named.get("name", "") if "/plugins/" in conn.url.path else ""


class ActivityLog:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        found = None
        if scope["type"] == "http" and scope["method"] not in ("GET", "HEAD", "OPTIONS"):
            found = activity.kind_of(scope["method"], scope["path"])
        if found is None:
            await self.app(scope, receive, send)
            return
        kind, named = found
        conn = HTTPConnection(scope)
        # Read before the request: a VM deleted has no name any more.
        target = await run_in_threadpool(_target, conn, named)
        pending = activity.begin(kind, target, named.get("detail", ""))
        status, body = 500, b""

        async def watched(message: Message) -> None:
            nonlocal status, body
            if message["type"] == "http.response.start":
                status = message["status"]
            elif status >= 400 and len(body) < MAX_ERROR_BODY:
                body += message.get("body", b"")
            await send(message)

        try:
            await self.app(scope, receive, watched)
        finally:
            role = scope.get("state", {}).get("role")
            guest = role in ("guest", "viewer") or kind in ("login", "logout")
            address = conn.client.host if conn.client else "?"
            name = scope.get("state", {}).get("account")
            who = f"{name} ({address})" if name else address
            pending.entry.who = who if guest else "owner"
            # Someone not signed in only appears with a wrong password: the
            # lockout bounds how many of those there can be.
            told = role is not None or guest
            if status >= 400:
                pending.entry.error, pending.entry.message = _error(body, status)
            if told and not pending.deferred:
                log: activity.Activity = conn.app.state.activity
                await run_in_threadpool(log.add, pending.entry)


def _error(body: bytes, status: int) -> tuple[str, str]:
    """The code and the message of a refusal."""
    try:
        error = json.loads(body)["error"]
        # What a wrong request held is not repeated: it may be a password.
        detail = "" if error["code"] == "request.invalid" else str(error["detail"])
        return str(error["code"]), detail
    except (ValueError, KeyError, TypeError):
        return f"HTTP {status}", ""
