"""The running virtual machines: starting them, driving them, noticing their end.

QEMU does not lock disk images on Windows, so nothing but this module keeps a
VM from running twice: a VM starts only once its control socket was tried and
nobody answered there.
"""

from __future__ import annotations

import contextlib
import json
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from ..common.causes import failure
from ..errors import BackendError, Conflict, Failed
from ..events import EventSink, VmEvent, VmEventKind
from ..types import DirectBoot, DomainState, PowerAction
from . import command, kept_state, live_copy, process
from .agent import AgentError, ask
from .command import Engine, Sockets
from .folders import Server
from .qmp import Qmp, QmpBusy, QmpClosed, QmpError, QmpLate
from .store import Card, Machine, Store, from_json, to_json, write_json

STOP_TIMEOUT = 20.0

_STATES: dict[str, DomainState] = {
    "running": "running",
    "paused": "paused",
    "suspended": "suspended",
    "shutdown": "shutting_down",
    "guest-panicked": "crashed",
    "internal-error": "crashed",
    "io-error": "paused",
    "prelaunch": "paused",
    "save-vm": "paused",
    "restore-vm": "paused",
}


class Wiring(Protocol):
    """The networks, as running VMs need them."""

    def plug(self, card: Card) -> None:
        """Listen for the card on its network; Conflict when that one is stopped."""

    def unplug(self, card: Card) -> None: ...


@dataclass(slots=True)
class Live:
    """A running VM: its control channel, and its definition when it started."""

    qmp: Qmp
    machine: Machine
    state: DomainState = "running"
    # Asked to shut down: the guest is doing it.
    leaving: bool = False


class Runtime:
    def __init__(
        self,
        store: Store,
        folder: Path,
        program: str,
        engine: Callable[[], Engine],
        wiring: Wiring,
    ) -> None:
        self._store = store
        self._folder = folder
        self._program = program
        self._engine = engine
        self._wiring = wiring
        self._folders = Server()
        self._live: dict[str, Live] = {}
        self._ended: dict[str, threading.Event] = {}
        # Powered off from here, not by their system.
        self._stopped: set[str] = set()
        self._lock = threading.RLock()
        self._sinks: list[EventSink] = []

    # Events

    def subscribe(self, sink: EventSink) -> None:
        with self._lock:
            self._sinks.append(sink)

    def unsubscribe(self, sink: EventSink) -> None:
        with self._lock, contextlib.suppress(ValueError):
            self._sinks.remove(sink)

    def tell(self, uuid: str, kind: VmEventKind = "changed") -> None:
        for sink in list(self._sinks):
            sink.vm_event(VmEvent(uuid, kind))

    def _on_event(self, uuid: str, name: str, data: dict[str, Any]) -> None:
        """From the reading thread of the VM: nothing here may wait for QEMU."""
        live = self._live.get(uuid)
        if live is None:
            return
        if name == "VSERPORT_CHANGE":
            if data.get("id") == "folders" and not data.get("open"):
                self._folders.again(uuid)
            return
        if name == "RESET":
            if data.get("guest"):
                self.tell(uuid, "rebooted")
            return
        if name == "POWERDOWN":
            live.leaving = True
        elif name in ("STOP", "SUSPEND"):
            live.state = "suspended" if name == "SUSPEND" else "paused"
        elif name in ("RESUME", "WAKEUP"):
            live.state = "running"
        elif name == "SHUTDOWN":
            live.state = "shutting_down"
        elif name == "GUEST_PANICKED":
            live.state = "crashed"
            if live.machine.on_crash == "restart":
                threading.Thread(target=self._restart_crashed, args=(live,), daemon=True).start()
        else:
            return
        self.tell(uuid)

    def _restart_crashed(self, live: Live) -> None:
        with contextlib.suppress(QmpError, QmpClosed):
            live.qmp.execute("system_reset")
            live.qmp.execute("cont")

    def _on_close(self, uuid: str) -> None:
        # Off only once its disks can be copied, changed or deleted.
        closing = self._live.get(uuid)
        if closing is not None:
            process.wait_gone(closing.qmp.pid, STOP_TIMEOUT / 2)
        with self._lock:
            live = self._live.pop(uuid, None)
            ended = self._ended.pop(uuid, None)
            self._started_file(uuid).unlink(missing_ok=True)
        self._folders.stop(uuid)
        if live is not None:
            for card in live.machine.nics:
                with contextlib.suppress(BackendError):
                    self._wiring.unplug(card)
        if ended is not None:
            ended.set()
        self.tell(uuid)

    # Processes

    def sockets(self, uuid: str) -> Sockets:
        return Sockets(self._folder, uuid)

    def _log(self, uuid: str) -> Path:
        return self._folder / f"{uuid}.log"

    def forget(self, uuid: str) -> None:
        """What QEMU wrote goes with its virtual machine."""
        with contextlib.suppress(OSError):
            self._log(uuid).unlink()

    def _started_file(self, uuid: str) -> Path:
        return self._folder / f"{uuid}.json"

    def _hooks(self, uuid: str) -> tuple[Callable[[str, dict[str, Any]], None], Callable[[], None]]:
        return (
            lambda name, data: self._on_event(uuid, name, data),
            lambda: self._on_close(uuid),
        )

    def find_running(self) -> None:
        """Take back the VMs left running by a former KVM Studio."""
        found = []
        for path in self._folder.glob("*.json"):
            uuid = path.stem
            with self._lock:
                if uuid in self._live:
                    continue
                try:
                    qmp = process.attach(self.sockets(uuid).control, *self._hooks(uuid))
                except QmpBusy:
                    continue
                if qmp is None:
                    path.unlink(missing_ok=True)
                    continue
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    machine, qmp.pid = from_json(data["machine"]), int(data["pid"])
                    status = str(qmp.execute("query-status")["status"])
                except (OSError, ValueError, TypeError, KeyError, QmpError, QmpClosed):
                    qmp.close()
                    continue
                self._live[uuid] = Live(qmp, machine, _STATES.get(status, "unknown"))
                self._ended[uuid] = threading.Event()
                self._folders.start(machine, self.sockets(uuid).folders)
                found.append(uuid)
        # QEMU answers to one program at a time: nobody else is making these copies.
        for uuid in found:
            live_copy.drop_cut(self, uuid)

    def save_live(self, live: Live) -> None:
        """What runs changed (a card, a disk, a disc): the next KVM Studio must know."""
        data = {"pid": live.qmp.pid, "machine": to_json(live.machine)}
        write_json(self._started_file(live.machine.uuid), data)

    def live(self, uuid: str) -> Live | None:
        return self._live.get(uuid)

    def active(self, uuid: str) -> bool:
        return uuid in self._live

    def not_suspended(self, uuid: str) -> None:
        """Its saved memory goes with its disks as they are: nothing else may write there."""
        if self._store.get(uuid).suspended is not None:
            raise Conflict("vm.suspended", "The memory of the virtual machine is saved")

    def state(self, uuid: str) -> DomainState:
        live = self._live.get(uuid)
        if live is None:
            return "shutoff"
        return "shutting_down" if live.leaving and live.state == "running" else live.state

    def stopped(self, uuid: str) -> bool:
        return uuid in self._stopped

    def running(self) -> list[Live]:
        return sorted(list(self._live.values()), key=lambda v: v.machine.name.casefold())

    def execute(self, uuid: str, command: str, /, **arguments: Any) -> Any:
        """A command to a running VM, its refusal as an error of the backend."""
        live = self._live.get(uuid)
        if live is None:
            raise Conflict("libvirt.invalid_state", "The virtual machine is not running")
        try:
            return live.qmp.execute(command, **arguments)
        except QmpLate as exc:
            raise Failed("vm.no_answer", str(exc)) from exc
        except QmpClosed as exc:
            raise Conflict("libvirt.invalid_state", "The virtual machine has stopped") from exc
        except QmpError as exc:
            raise failure(str(exc)) from exc

    # Power

    def power(self, uuid: str, action: PowerAction) -> None:
        machine = self._store.get(uuid)
        if self.active(uuid) == (action == "start"):
            state = "running" if action == "start" else "not running"
            raise Conflict("libvirt.invalid_state", f"The virtual machine is {state}")
        if action == "start":
            self.start(machine)
        elif action == "shutdown":
            self.execute(uuid, "system_powerdown")
        elif action == "reboot":
            # QEMU has no "reboot" button: the guest agent asks the system, and
            # without one the guest is told to shut down, then started again.
            self._reboot(uuid)
        elif action == "reset":
            self.execute(uuid, "system_reset")
        elif action == "pause":
            self.execute(uuid, "stop")
        elif action == "resume":
            self.execute(uuid, "cont")
        else:
            self.stop(uuid)

    def start(
        self, machine: Machine, *, paused: bool = False, boot: DirectBoot | None = None
    ) -> None:
        uuid = machine.uuid
        with self._lock:
            if uuid in self._live:
                raise Conflict("libvirt.invalid_state", "The virtual machine is running")
            sockets = self.sockets(uuid)
            not_running_elsewhere(sockets.control)
            engine = self._engine()
            kept_state.make_variables(machine, engine)
            plugged: list[Card] = []
            try:
                for card in machine.nics:
                    self._wiring.plug(card)
                    plugged.append(card)
                for path in (sockets.display, sockets.serial, sockets.agent, sockets.folders):
                    path.unlink(missing_ok=True)
                # Paused until it is known here: no event of its start is lost.
                args = [self._program, *command.build(machine, engine, sockets), "-S"]
                if boot is not None:
                    args += command.direct_boot(boot)
                qmp = process.launch(args, sockets.control, self._log(uuid), *self._hooks(uuid))
                self._live[uuid] = Live(qmp, machine, "paused")
                self._stopped.discard(uuid)
                self._ended[uuid] = threading.Event()
                self.save_live(self._live[uuid])
                self._folders.start(machine, sockets.folders)
                for card in machine.nics:
                    if not card.connected:
                        self.execute(uuid, "set_link", name=command.card_id(card.mac), up=False)
                if not paused:
                    self.execute(uuid, "cont")
            except Exception:
                if uuid in self._live:
                    self.stop(uuid)
                else:
                    for card in plugged:
                        self._wiring.unplug(card)
                raise
        self.tell(uuid)

    def stop(self, uuid: str) -> None:
        """Power off: QEMU writes what it holds of the disks, then ends."""
        live = self._live.get(uuid)
        ended = self._ended.get(uuid)
        if live is None or ended is None:
            return
        self._stopped.add(uuid)
        with contextlib.suppress(QmpError, QmpClosed):
            live.qmp.execute("quit")
        if not self.wait_end(uuid, STOP_TIMEOUT, ended):
            raise Failed("libvirt.error", "QEMU does not stop")

    def wait_end(self, uuid: str, timeout: float, ended: threading.Event | None = None) -> bool:
        ended = ended or self._ended.get(uuid)
        return ended is None or ended.wait(timeout)

    def ask_agent(self, uuid: str, command: str, /, **options: Any) -> Any:
        """A command to the guest agent; AgentError when none has opened its channel.

        Nobody reads what is sent before that: the connections would pile up, until Windows
        refuses the next ones.
        """
        channels = self.execute(uuid, "query-chardev")
        if not any(c["label"] == "agent" and c["frontend-open"] for c in channels):
            raise AgentError("QEMU guest agent is not connected")
        return ask(self.sockets(uuid).agent, command, **options)

    def _reboot(self, uuid: str) -> None:
        try:
            self.ask_agent(uuid, "guest-shutdown", answer=False, mode="reboot")
        except AgentError:
            ended = self._ended.get(uuid)
            self.execute(uuid, "system_powerdown")
            threading.Thread(target=self._start_again, args=(uuid, ended), daemon=True).start()

    def _start_again(self, uuid: str, ended: threading.Event | None) -> None:
        if ended is not None and ended.wait(300):
            with contextlib.suppress(BackendError):
                self.start(self._store.get(uuid))

    def close(self) -> None:
        """Forget the running VMs, which go on without KVM Studio."""
        with self._lock:
            lives = list(self._live.values())
            self._live.clear()
            self._ended.clear()
        for live in lives:
            self._folders.stop(live.machine.uuid)
            live.qmp.close()


def not_running_elsewhere(control: Path) -> None:
    """Two processes on the same disks would destroy them."""
    try:
        other = process.attach(control)
    except QmpBusy as exc:
        raise Conflict(
            "libvirt.invalid_state", "The virtual machine runs under another KVM Studio"
        ) from exc
    if other is not None:
        other.close()
        raise Conflict("libvirt.invalid_state", "The virtual machine is running")
