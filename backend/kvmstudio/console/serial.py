"""Serial console (F-63): a WebSocket bridged to the VM's serial console.

The backend opens the console (with libvirt, a non-blocking stream read from
its event loop); the bytes hop to the asyncio loop here. Firewalls and
appliances often have no graphical display, only this.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable
from typing import Any

from fastapi import WebSocket
from starlette.concurrency import run_in_threadpool

from ..auth.roles import reaches, socket_role
from ..backend import Backend
from ..backend.errors import from_native
from ..backend.protocol import SerialChannel
from ..context import get_context
from ..errors import status_of

ACCEPTED_PROTOCOL = "binary"


# Opens the serial console of a VM; it receives the app's backend.
SerialOpener = Callable[[Any, str], SerialChannel]


def open_serial(backend: Backend, uuid: str) -> SerialChannel:
    """The default opener: the serial console, through the backend."""
    return backend.console.open_serial(uuid)


async def serial_console(websocket: WebSocket, uuid: str) -> None:
    ctx = get_context(websocket)
    role = socket_role(websocket)
    if role is None or not reaches(websocket, uuid):
        await websocket.close(code=4401)
        return
    try:
        channel = await run_in_threadpool(ctx.open_serial, ctx.backend, uuid)
    except Exception as exc:
        error = from_native(exc)
        if error is None:
            raise
        await websocket.accept(subprotocol=ACCEPTED_PROTOCOL)
        await websocket.close(code=4000 + status_of(error), reason=error.code)
        return
    await websocket.accept(subprotocol=ACCEPTED_PROTOCOL)

    loop = asyncio.get_running_loop()
    incoming: asyncio.Queue[bytes | None] = asyncio.Queue()

    def on_data(data: bytes | None) -> None:
        loop.call_soon_threadsafe(incoming.put_nowait, data)

    channel.start(on_data, lambda: on_data(None))

    async def to_vm() -> None:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                return
            if role == "viewer":
                continue  # it only looks
            data = message.get("bytes") or message.get("text", "").encode()
            await run_in_threadpool(channel.send, data)

    async def to_browser() -> None:
        while (chunk := await incoming.get()) is not None:
            await websocket.send_bytes(chunk)

    tasks = [asyncio.create_task(to_vm()), asyncio.create_task(to_browser())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        # Also when this coroutine is cancelled (server stopping): the stream
        # would otherwise keep the VM's console taken.
        for task in tasks:
            task.cancel()
        channel.close()
    for task in tasks:
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task
    if tasks[1] in done:
        # The VM side ended (guest powered off): tell the browser.
        with contextlib.suppress(Exception):
            await websocket.close(code=1000)
