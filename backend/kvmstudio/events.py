"""Live updates: the backend's VM events pushed to every open /ws/events socket.

The backend calls us from its own thread; we hop to the asyncio loop, fetch
the new state of the VM and broadcast a small JSON message:

    {"type": "vm.changed", "vm": {...VmSummary...}}
    {"type": "vm.removed", "uuid": "..."}
    {"type": "library.changed"}  (folders created, renamed, deleted, VMs moved)
    {"type": "snapshots.changed", "uuid": "..."}  (a snapshot task ended)
    {"type": "console.viewers", "uuid": "...", "count": N}  (people on a console)
    {"type": "connection", "state": "lost" | "restored"}
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import Callable
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from .auth.roles import only_vms, socket_role
from .auth.token import offered_subprotocols
from .backend import NotFound
from .backend.errors import from_native
from .backend.events import VmEvent
from .backend.select import as_backend

EVENTS_PROTOCOL = "kvmstudio.events"
RECONNECT_INTERVAL = 3.0
QUEUE_SIZE = 256

Message = dict[str, Any]
Describe = Callable[[str], Message | None]
OnReboot = Callable[[str], object]

log = logging.getLogger(__name__)


class EventHub:
    """Takes the backend's events to the open /ws/events sockets."""

    def __init__(self, backend: Any, describe: Describe, on_reboot: OnReboot | None = None) -> None:
        # backend: the app's backend, or anything as_backend turns into one.
        self._events = as_backend(backend).events
        self._describe = describe
        self._on_reboot_hook = on_reboot
        self._loop: asyncio.AbstractEventLoop | None = None
        self._subscribers: set[asyncio.Queue[Message]] = set()
        self._connected = False
        self._was_connected = False
        self._watchdog: asyncio.Task[None] | None = None
        self._pending: set[asyncio.Task[None]] = set()
        self._events.subscribe(self)

    # Called by the backend, from any thread.
    def vm_event(self, event: VmEvent) -> None:
        if event.kind == "rebooted":
            if self._on_reboot_hook is not None:
                self._call_soon(self._spawn_reboot, event.uuid)
            return
        self._call_soon(self._spawn, event.uuid, event.kind == "removed")

    def connection_lost(self) -> None:
        self._call_soon(self._lost)

    def _on_reboot(self, _conn: object, dom: Any, _opaque: object) -> None:
        """A guest rebooted itself, told with the hypervisor's domain object."""
        self.vm_event(VmEvent(str(dom.UUIDString()), "rebooted"))

    def _call_soon(self, fn: Any, *args: Any) -> None:
        loop = self._loop
        if loop is not None:
            with contextlib.suppress(RuntimeError):  # loop already closed
                loop.call_soon_threadsafe(fn, *args)

    # Asyncio side.
    def _spawn(self, uuid: str, removed: bool) -> None:
        task = asyncio.ensure_future(self._domain_event(uuid, removed))
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    def _spawn_reboot(self, uuid: str) -> None:
        task = asyncio.ensure_future(self._rebooted(uuid))
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    async def _rebooted(self, uuid: str) -> None:
        hook = self._on_reboot_hook
        if hook is None:
            return
        try:
            await run_in_threadpool(hook, uuid)
        except Exception as exc:
            error = from_native(exc)
            if error is None:
                raise
            log.warning("after the reboot of %s: %s", uuid, error.detail)

    async def _domain_event(self, uuid: str, removed: bool) -> None:
        if removed:
            self.broadcast({"type": "vm.removed", "uuid": uuid})
            return
        try:
            vm = await run_in_threadpool(self._describe, uuid)
        except Exception as exc:
            error = from_native(exc)
            if error is None:
                raise
            if isinstance(error, NotFound):
                self.broadcast({"type": "vm.removed", "uuid": uuid})
            else:
                # Could not read it now (VM being defined elsewhere): resync.
                self.broadcast({"type": "library.changed"})
            return
        if vm is None:
            # A transient domain that stopped no longer exists.
            self.broadcast({"type": "vm.removed", "uuid": uuid})
        else:
            self.broadcast({"type": "vm.changed", "vm": vm})

    def _lost(self) -> None:
        if self._connected:
            self._connected = False
            self.broadcast({"type": "connection", "state": "lost"})

    async def _keep_connected(self) -> None:
        """Reopen the connection after a drop so events flow again."""
        while True:
            if not self._connected:
                try:
                    await run_in_threadpool(self._events.ping)
                except Exception as exc:
                    if from_native(exc) is None:  # not told by the hypervisor: a fault of ours
                        log.exception("while reaching the hypervisor")
                else:
                    self._connected = True
                    if self._was_connected:
                        self.broadcast({"type": "connection", "state": "restored"})
                    self._was_connected = True
            await asyncio.sleep(RECONNECT_INTERVAL)

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._watchdog = asyncio.create_task(self._keep_connected())

    async def stop(self) -> None:
        if self._watchdog is not None:
            self._watchdog.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._watchdog
        for task in list(self._pending):
            task.cancel()
        self._loop = None
        self._events.unsubscribe(self)

    def subscribe(self) -> asyncio.Queue[Message]:
        queue: asyncio.Queue[Message] = asyncio.Queue(QUEUE_SIZE)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[Message]) -> None:
        self._subscribers.discard(queue)

    def broadcast(self, message: Message) -> None:
        """To every socket; from any thread, the queues belonging to the loop."""
        try:
            here = asyncio.get_running_loop()
        except RuntimeError:
            here = None
        if self._loop is None or here is self._loop:
            self._tell(message)
        else:
            self._call_soon(self._tell, message)

    def _tell(self, message: Message) -> None:
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(message)
            except asyncio.QueueFull:
                # A stalled client: make it resync instead of growing memory.
                with contextlib.suppress(asyncio.QueueEmpty):
                    while True:
                        queue.get_nowait()
                queue.put_nowait({"type": "connection", "state": "restored"})


def concerns(message: Message, vms: frozenset[str] | None) -> bool:
    """Whether to tell it to who is kept to these VMs."""
    if vms is None or message["type"] in ("library.changed", "connection"):
        return True
    return message.get("uuid", message.get("vm", {}).get("uuid")) in vms


async def events_socket(websocket: WebSocket) -> None:
    protocols = websocket.scope.get("subprotocols", [])
    if socket_role(websocket) is None or EVENTS_PROTOCOL not in (offered_subprotocols(protocols)):
        await websocket.close(code=4401)
        return
    hub: EventHub = websocket.app.state.events
    queue, vms = hub.subscribe(), only_vms(websocket)
    await websocket.accept(subprotocol=EVENTS_PROTOCOL)

    async def drain_client() -> None:
        # Nothing is expected from the client; this notices when it leaves.
        with contextlib.suppress(WebSocketDisconnect):
            while True:
                await websocket.receive_text()

    reader = asyncio.create_task(drain_client())
    try:
        while not reader.done():
            getter = asyncio.create_task(queue.get())
            done, _ = await asyncio.wait({getter, reader}, return_when=asyncio.FIRST_COMPLETED)
            if getter not in done:
                getter.cancel()
                break
            if concerns(getter.result(), vms):
                await websocket.send_text(json.dumps(getter.result()))
    except WebSocketDisconnect:
        pass
    finally:
        hub.unsubscribe(queue)
        reader.cancel()
