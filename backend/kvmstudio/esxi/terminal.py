"""The shell of an ESXi server: a terminal of this computer in which ssh runs.

SSH is on for as long as the terminal is open, when it was off before.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import subprocess
import sys

from fastapi import WebSocket
from starlette.concurrency import run_in_threadpool

from ..errors import ApiException
from ..pve import ssh
from ..pve.console import sized
from . import ssh_disk
from .client import EsxiClient

if sys.platform != "win32":
    import fcntl
    import pty
    import struct
    import termios

_CHUNK = 65536
_TRIES = 15


def _resize(terminal: int, text: str) -> None:
    size = sized(text)
    if size is not None and sys.platform != "win32":
        cols, rows = size
        fcntl.ioctl(terminal, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


async def _answers(client: EsxiClient) -> None:
    """The service has just been turned on: it takes a moment."""
    for _ in range(_TRIES):
        with contextlib.suppress(OSError, TimeoutError):
            _, writer = await asyncio.wait_for(asyncio.open_connection(client.host, 22), 3)
            writer.close()
            return
        await asyncio.sleep(1)
    raise ApiException(503, "pve.ssh_unreachable", f"{client.host} does not answer on SSH")


async def shell(websocket: WebSocket, client: EsxiClient) -> None:
    """Until one of the two ends. Linux only."""
    if sys.platform == "win32":
        raise ApiException(409, "copy.not_here", "Not on this system")
    on = ssh_disk.turned_on(client)
    await run_in_threadpool(on.__enter__)
    ours, theirs = pty.openpty()
    try:
        await _answers(client)
        key = await run_in_threadpool(ssh_disk.host_key, client)
        with ssh.login(client.host, key, client.secret, client.username) as (_, start):
            proc = start(["-tt"], "", theirs)
            os.close(theirs)
            theirs = -1
            await _joined(websocket, ours, proc)
    finally:
        os.close(ours)
        if theirs >= 0:
            os.close(theirs)
        await run_in_threadpool(on.__exit__, None, None, None)


async def _joined(websocket: WebSocket, terminal: int, proc: subprocess.Popen[bytes]) -> None:
    loop = asyncio.get_running_loop()
    said: asyncio.Queue[bytes] = asyncio.Queue()

    def readable() -> None:
        try:
            data = os.read(terminal, _CHUNK)
        except OSError:  # ssh ended
            data = b""
        if not data:
            loop.remove_reader(terminal)
        said.put_nowait(data)

    async def to_server() -> None:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                return
            if data := message.get("bytes"):
                await run_in_threadpool(os.write, terminal, data)
            elif text := message.get("text"):
                _resize(terminal, text)

    async def to_browser() -> None:
        while data := await said.get():
            await websocket.send_bytes(data)

    loop.add_reader(terminal, readable)
    tasks = [asyncio.create_task(to_server()), asyncio.create_task(to_browser())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        loop.remove_reader(terminal)
        for task in tasks:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        proc.terminate()
        await run_in_threadpool(proc.wait)
