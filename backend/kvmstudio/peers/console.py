"""The consoles of a peer's VMs: our WebSocket joined to the peer's."""

from __future__ import annotations

import asyncio
import contextlib
import re

from fastapi import WebSocket
from starlette.concurrency import run_in_threadpool
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from ..auth.roles import socket_role
from ..console.vnc import ACCEPTED_PROTOCOL
from ..errors import ApiException
from .peers import Peers

_UUID = re.compile(r"[0-9A-Fa-f-]{36}")


async def _relay(websocket: WebSocket, peer_id: str, uuid: str, kind: str) -> None:
    if socket_role(websocket) != "owner":
        await websocket.close(code=4401)
        return
    await websocket.accept(subprotocol=ACCEPTED_PROTOCOL)
    peers: Peers = websocket.app.state.peers
    code, reason = 1000, ""
    try:
        if not _UUID.fullmatch(uuid):
            raise ApiException(404, "peer.no_vm", "not a VM")
        client = peers.client(peer_id)
        # A session that ended is opened again here: the socket below cannot do it.
        await run_in_threadpool(client.request, "GET", "/api/info")
        async with connect(
            f"wss://{client.address}/api/vms/{uuid}/{kind}",
            ssl=client.tls,
            additional_headers={"Cookie": client.cookie},
            subprotocols=[ACCEPTED_PROTOCOL],  # type: ignore[list-item]
            compression=None,
            max_size=None,
            proxy=None,
        ) as remote:

            async def to_vm() -> None:
                while True:
                    message = await websocket.receive()
                    if message["type"] == "websocket.disconnect":
                        return
                    data = message.get("bytes")
                    await remote.send(data if data is not None else message.get("text") or "")

            async def to_browser() -> None:
                async for message in remote:
                    if isinstance(message, bytes):
                        await websocket.send_bytes(message)
                    else:
                        await websocket.send_text(message)

            tasks = [asyncio.create_task(to_vm()), asyncio.create_task(to_browser())]
            _done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            for task in tasks:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
            # Why the peer ended it: the interface explains its codes.
            if remote.close_code is not None and 4000 <= remote.close_code < 5000:
                code, reason = remote.close_code, remote.close_reason or ""
    except ApiException as exc:
        code, reason = 4404, exc.code
    except (WebSocketException, OSError):
        pass
    with contextlib.suppress(Exception):
        await websocket.close(code=code, reason=reason)


async def peer_vnc(websocket: WebSocket, peer_id: str, uuid: str) -> None:
    await _relay(websocket, peer_id, uuid, "console")


async def peer_serial(websocket: WebSocket, peer_id: str, uuid: str) -> None:
    await _relay(websocket, peer_id, uuid, "serial")
