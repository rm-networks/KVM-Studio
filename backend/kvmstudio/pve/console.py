"""The console of a remote VM: our WebSocket bridged to the server's.

The browser never talks to the server, nor sees its ticket: it only gets the
password of this one VNC session.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import WebSocket
from starlette.concurrency import run_in_threadpool
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from ..auth.roles import socket_role
from ..console.vnc import ACCEPTED_PROTOCOL
from ..errors import ApiException
from .servers import Connections
from .vms import ConsoleTickets

# The server ends a terminal that stays silent for longer.
_TERMINAL_PING_S = 30
# The path of a ticket for the terminal of a server itself.
TERMINAL = "terminal"


def _typed(data: bytes) -> bytes:
    """What the terminal of the server reads: a kind, a length, then the keys."""
    return b"0:%d:%s" % (len(data), data)


def sized(text: str) -> tuple[int, int] | None:
    """{"cols": 80, "rows": 24}."""
    try:
        size = json.loads(text)
        cols, rows = int(size["cols"]), int(size["rows"])
    except (ValueError, TypeError, KeyError):
        return None
    return (cols, rows) if 0 < cols < 1000 and 0 < rows < 1000 else None


async def pve_console(websocket: WebSocket, server_id: str) -> None:
    await _relay(websocket, server_id, websocket.app.state.pve_servers, "/api2/json")


async def esxi_console(websocket: WebSocket, server_id: str) -> None:
    from ..esxi.terminal import shell  # it uses this module

    await _relay(websocket, server_id, websocket.app.state.esxi_servers, "", None, shell)


async def _relay(
    websocket: WebSocket,
    server_id: str,
    servers: Connections[Any],
    base: str,
    ping_s: float | None = 20,
    own: Callable[[WebSocket, Any], Awaitable[None]] | None = None,
) -> None:
    """ping_s: how often the server is asked if it is there; an ESXi one hangs up when asked.
    own: opens a terminal of the server that does not go through its web address.
    """
    if socket_role(websocket) != "owner":
        await websocket.close(code=4401)
        return
    tickets: ConsoleTickets = websocket.app.state.pve_tickets
    ticket = tickets.take(websocket.query_params.get("key", ""), server_id)
    await websocket.accept(subprotocol=ACCEPTED_PROTOCOL)
    if ticket is None:
        await websocket.close(code=4404, reason="pve.no_console")
        return
    try:
        client = servers.client(server_id)
        if own is not None and ticket.path == TERMINAL:
            await own(websocket, client)
            return
        headers = await run_in_threadpool(client.headers)
        path = client.screen(ticket.path) if base else ticket.path
        address, port = ticket.at or (client.host, client.port)
        context = client.tls
        if ticket.at is not None:
            context = await run_in_threadpool(client.tls_of, address, port)
        host = f"[{address}]" if ":" in address else address
        headers.pop("CSRFPreventionToken", None)
        async with connect(
            f"wss://{host}:{port}{base}{path}",
            ssl=context,
            additional_headers=headers,
            subprotocols=["binary"],  # type: ignore[list-item]
            compression=None,
            max_size=None,
            proxy=None,
            ping_interval=ping_s,
        ) as remote:
            if ticket.user:
                await remote.send(f"{ticket.user}:{ticket.password}\n".encode())

            async def to_vm() -> None:
                while True:
                    message = await websocket.receive()
                    if message["type"] == "websocket.disconnect":
                        return
                    data, text = message.get("bytes"), message.get("text")
                    if not ticket.user:
                        await remote.send(data or (text or "").encode())
                    elif data:
                        await remote.send(_typed(data))
                    elif text and (size := sized(text)):
                        await remote.send(b"1:%d:%d:" % size)

            async def ping() -> None:
                while True:
                    await asyncio.sleep(_TERMINAL_PING_S)
                    await remote.send(b"2")

            async def to_browser() -> None:
                greeting = bool(ticket.user)
                async for message in remote:
                    data = message if isinstance(message, bytes) else message.encode()
                    if greeting:  # "OK", then the terminal
                        greeting, data = False, data.removeprefix(b"OK")
                    if data:
                        await websocket.send_bytes(data)

            tasks = [asyncio.create_task(to_vm()), asyncio.create_task(to_browser())]
            if ticket.user:
                tasks.append(asyncio.create_task(ping()))
            _done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            for task in tasks:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
    except (ApiException, WebSocketException, OSError):
        pass  # the browser is told the console ended, and may ask for another
    with contextlib.suppress(Exception):
        await websocket.close(code=1000)
