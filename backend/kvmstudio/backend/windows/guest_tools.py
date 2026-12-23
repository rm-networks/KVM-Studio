"""The guest tools of a VM: its agent, and the CD that installs them."""

from __future__ import annotations

import json
from typing import Any

from ...config import Config
from ...errors import ApiException
from ..common.tools_cd import LINUX_COMMAND, build_iso, checked_virtio_iso, tools_dir, virtio_iso
from ..errors import Conflict
from ..profiles import PROFILES
from ..types import GuestFamily, GuestToolsState
from .agent import AgentError, AgentRefused, ask
from .hardware import HardwareOf
from .runtime import Runtime
from .store import Machine, Store

AGENT_TIMEOUT = 30.0
FAMILIES: tuple[GuestFamily, ...] = ("windows", "linux", "bsd", "other")


def _family(machine: Machine) -> GuestFamily | None:
    chosen = machine.metadata.get("family")
    profile = PROFILES.get(machine.metadata.get("profile", ""))
    guess = chosen or (profile.family if profile is not None else None)
    return next((f for f in FAMILIES if f == guess and f != "other"), None)


def _saved(machine: Machine) -> dict[str, str]:
    """What the drives held before the CD: target -> path."""
    return dict(json.loads(machine.metadata.get("tools_media") or "{}"))


class GuestTools:
    def __init__(self, store: Store, runtime: Runtime, hardware: HardwareOf) -> None:
        self._store = store
        self._runtime = runtime
        self._hardware = hardware

    def agent_responds(self, uuid: str) -> bool:
        self._store.get(uuid)
        if not self._runtime.active(uuid):
            return False
        try:
            ask(self._runtime.sockets(uuid).agent, "guest-ping")
        except AgentError:
            return False
        return True

    def ask_agent(self, uuid: str, command: str, arguments: dict[str, Any]) -> Any:
        self._store.get(uuid)
        if not self._runtime.active(uuid):
            raise Conflict("guest.no_agent", "The virtual machine is not running")
        try:
            path = self._runtime.sockets(uuid).agent
            return ask(path, command, timeout=AGENT_TIMEOUT, **arguments)
        except AgentRefused as exc:
            raise Conflict("guest.refused", str(exc)) from exc
        except AgentError as exc:
            raise Conflict("guest.no_agent", str(exc)) from exc

    def state(self, config: Config, uuid: str) -> GuestToolsState:
        machine = self._store.get(uuid)
        state, iso = virtio_iso(config)
        return GuestToolsState(
            active=self._runtime.active(uuid),
            family=_family(machine),
            agent=self.agent_responds(uuid),
            inserted=bool(_saved(machine)),
            virtio_win=str(iso) if iso else None,
            virtio_state=state,
            linux_command=LINUX_COMMAND,
        )

    def insert(self, config: Config, uuid: str, family: GuestFamily) -> tuple[str, bool]:
        """The drive that holds the CD already, else an empty one, else any: put back at eject."""
        if family not in ("windows", "linux"):
            raise ApiException(422, "guest.unsupported", f"no guest tools for {family} guests")
        machine = self._store.get(uuid)
        saved = _saved(machine)
        live = self._runtime.live(uuid)
        running = {d.target for d in live.machine.drives("cdrom")} if live else None
        drives = sorted(
            machine.drives("cdrom"),
            key=lambda d: (
                running is not None and d.target not in running,
                d.target not in saved,
                d.path is not None,
            ),
        )
        if drives:
            target, previous = drives[0].target, drives[0].path
        else:
            (target, _waits), previous = self._hardware.add_cdrom(uuid, None), None
        if target in saved:
            # Out while it is written again: Windows keeps a file in use locked.
            self._hardware.set_media(uuid, target, None)
        virtio = checked_virtio_iso(config) if family == "windows" else None
        cd = build_iso(family, tools_dir(config) / f"kvmstudio-tools-{family}.iso", virtio)
        saved.setdefault(target, previous or "")
        self._hardware.set_media(uuid, target, str(cd))
        with self._store.edit(uuid) as edited:
            edited.metadata |= {"tools_media": json.dumps(saved), "family": family}
        return target, running is not None and target not in running

    def eject(self, uuid: str) -> list[str]:
        machine = self._store.get(uuid)
        present = {d.target for d in machine.drives("cdrom")}
        saved = {t: path for t, path in _saved(machine).items() if t in present}
        for target, path in saved.items():
            self._hardware.set_media(uuid, target, path or None)
        with self._store.edit(uuid) as edited:
            edited.metadata.pop("tools_media", None)
        return sorted(saved)
