"""The console of a remote VM: our WebSocket bridged to the server's.

The browser never talks to the server, nor sees its ticket: it only gets the
password of this one VNC session.
"""

from __future__ import annotations

import asyncio
import contextlib

from fastapi import WebSocket
from starlette.concurrency import run_in_threadpool
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from ..auth.roles import socket_role
from ..console.vnc import ACCEPTED_PROTOCOL
from ..errors import ApiException
from .servers import Servers
from .vms import ConsoleTickets


async def pve_console(websocket: WebSocket, server_id: str) -> None:
    if socket_role(websocket) != "owner":
        await websocket.close(code=4401)
        return
    servers: Servers = websocket.app.state.pve_servers
    tickets: ConsoleTickets = websocket.app.state.pve_tickets
    ticket = tickets.take(websocket.query_params.get("key", ""), server_id)
    await websocket.accept(subprotocol=ACCEPTED_PROTOCOL)
    if ticket is None:
        await websocket.close(code=4404, reason="pve.no_console")
        return
    try:
        client = servers.client(server_id)
        headers = await run_in_threadpool(client.headers)
        host = f"[{client.host}]" if ":" in client.host else client.host
        headers.pop("CSRFPreventionToken", None)
        async with connect(
            f"wss://{host}:{client.port}/api2/json{ticket.path}",
            ssl=client.tls,
            additional_headers=headers,
            subprotocols=["binary"],  # type: ignore[list-item]
            compression=None,
            max_size=None,
            proxy=None,
        ) as remote:

            async def to_vm() -> None:
                while True:
                    message = await websocket.receive()
                    if message["type"] == "websocket.disconnect":
                        return
                    await remote.send(message.get("bytes") or (message.get("text") or "").encode())

            async def to_browser() -> None:
                async for data in remote:
                    await websocket.send_bytes(data if isinstance(data, bytes) else data.encode())

            tasks = [asyncio.create_task(to_vm()), asyncio.create_task(to_browser())]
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
