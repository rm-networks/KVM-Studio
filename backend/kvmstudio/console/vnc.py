"""Graphical console: a WebSocket bridged to the domain's VNC server.

libvirt hands us a socket already connected to QEMU (virDomainOpenGraphicsFD),
so the VNC server never listens on a TCP port.
"""

from __future__ import annotations

import asyncio
import contextlib
import socket
from collections.abc import Callable
from typing import Any

from fastapi import WebSocket
from starlette.concurrency import run_in_threadpool

from ..auth.roles import reaches, socket_role
from ..backend import Backend
from ..backend.errors import from_native
from ..context import get_context
from ..errors import status_of
from .rfb_filter import ClientStream

ACCEPTED_PROTOCOL = "binary"

# Opens the display of a VM; it receives the app's backend (a test's opener may ignore it).
ConsoleOpener = Callable[[Any, str], socket.socket]


def open_console(backend: Backend, uuid: str) -> socket.socket:
    """The default opener: the VNC display, through the backend."""
    return backend.console.open_vnc(uuid)


# Shared console (F-104): from this many people on, the guest is not resized.
SHARED_FROM = 2


async def _pump(websocket: WebSocket, sock: socket.socket, uuid: str, *, only_look: bool) -> None:
    sock.setblocking(False)
    reader, writer = await asyncio.open_connection(sock=sock)
    viewers: dict[str, int] = websocket.app.state.viewers
    stream = ClientStream(lambda: viewers.get(uuid, 0) >= SHARED_FROM, only_look=only_look)

    async def to_vm() -> None:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                return
            data = message.get("bytes") or message.get("text", "").encode()
            writer.write(stream.feed(data))
            await writer.drain()

    async def to_browser() -> None:
        while chunk := await reader.read(65536):
            await websocket.send_bytes(chunk)

    tasks = [asyncio.create_task(to_vm()), asyncio.create_task(to_browser())]
    done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    for task in pending:
        task.cancel()
    for task in tasks:
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task
    writer.close()
    with contextlib.suppress(Exception):
        await writer.wait_closed()
    if tasks[1] in done:
        # The VM side ended (guest powered off): tell the browser.
        with contextlib.suppress(Exception):
            await websocket.close(code=1000)


async def vnc_console(websocket: WebSocket, uuid: str) -> None:
    ctx = get_context(websocket)
    role = socket_role(websocket)
    if role is None or not reaches(websocket, uuid):
        await websocket.close(code=4401)
        return
    try:
        sock = await run_in_threadpool(ctx.open_console, ctx.backend, uuid)
    except Exception as exc:
        error = from_native(exc)
        if error is None:
            raise
        await websocket.accept(subprotocol=ACCEPTED_PROTOCOL)
        await websocket.close(code=4000 + status_of(error), reason=error.code)
        return
    await websocket.accept(subprotocol=ACCEPTED_PROTOCOL)
    _viewers(websocket, uuid, +1)
    try:
        await _pump(websocket, sock, uuid, only_look=role == "viewer")
    finally:
        sock.close()
        _viewers(websocket, uuid, -1)


def _viewers(websocket: WebSocket, uuid: str, change: int) -> None:
    """People on the console of a VM (F-104), told to every open interface."""
    viewers: dict[str, int] = websocket.app.state.viewers
    count = max(0, viewers.get(uuid, 0) + change)
    if count:
        viewers[uuid] = count
    else:
        viewers.pop(uuid, None)
    websocket.app.state.events.broadcast({"type": "console.viewers", "uuid": uuid, "count": count})
