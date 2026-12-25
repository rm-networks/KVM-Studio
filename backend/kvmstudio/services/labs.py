"""A library folder started and stopped as one lab (F-121).

Each VM may have a rank and a pause: the ranks start one after the other,
each once the pauses of the one before are over, and stop in the opposite
order. A domain controller at rank 1 is there before its clients, and leaves
after them. Both are kept with the VM, so they follow it to another folder.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import groupby
from typing import Any

from ..backend import Backend
from ..config import Config
from ..errors import ApiException
from .tasks import Task
from .vm_view import VmEntry, all_vms

KEY = "lab-start"
MAX_RANK = 99
MAX_PAUSE = 600
# How long a rank may take to shut down: Windows installs its updates then.
STOP_WAIT_S = 300
_TICK = 0.5


@dataclass(frozen=True, slots=True)
class Place:
    # None: with the last ones, after every rank.
    rank: int | None = None
    # Seconds left to the VM, once it is started, before the next rank.
    pause: int = 0


@dataclass(frozen=True, slots=True)
class LabVm:
    vm: VmEntry
    place: Place


def place_of(metadata: dict[str, str]) -> Place:
    rank, _, pause = metadata.get(KEY, "").partition(":")
    if not (rank or "0").isdigit() or not (pause or "0").isdigit():
        return Place()
    return Place(
        min(int(rank), MAX_RANK) if rank and int(rank) > 0 else None,
        min(int(pause or 0), MAX_PAUSE),
    )


def _inside(folder: str, path: str) -> bool:
    return not folder or path == folder or path.startswith(f"{folder}/")


def lab(backend: Backend, config: Config, folder: str) -> list[LabVm]:
    """The VMs of a folder and of those below it, in the order they start."""
    places = {r.summary.uuid: place_of(r.metadata) for r in backend.vms.records()}
    found = [
        LabVm(vm, places.get(vm.uuid, Place()))
        for vm in all_vms(backend, config)
        if vm.managed and not vm.template and _inside(folder, vm.folder)
    ]
    return sorted(found, key=lambda v: (v.place.rank or MAX_RANK + 1, v.vm.name.lower()))


def set_places(backend: Backend, places: dict[str, Place]) -> None:
    for uuid, place in places.items():
        value = f"{place.rank or ''}:{place.pause}" if place != Place() else ""
        backend.vms.set_metadata(uuid, **{KEY: value})


def _ranks(vms: Sequence[LabVm]) -> list[list[LabVm]]:
    return [list(group) for _rank, group in groupby(vms, key=lambda v: v.place.rank)]


def _checked(backend: Backend, config: Config, folder: str) -> list[LabVm]:
    found = lab(backend, config, folder)
    if not found:
        raise ApiException(404, "lab.empty", f"No virtual machine in {folder or 'the library'}")
    return found


def _failed(name: str, exc: Exception) -> ApiException:
    # What depends on it would start without it: the rest waits.
    return ApiException(409, "lab.stopped_at", f"{name}: {getattr(exc, 'detail', exc)}")


def _networks_off(backend: Backend, vms: Sequence[VmEntry]) -> list[str]:
    """Those these VMs need to start: a VM does not start on a stopped network."""
    needed = {nic.network for vm in vms for nic in backend.hardware.get(vm.uuid).nics}
    return [n.name for n in backend.networks.all() if n.name in needed and not n.active]


def _wait(task: Task, seconds: float, over: Callable[[], bool] = lambda: False) -> bool:
    """False once the time is up; the person may cancel meanwhile."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if over():
            return True
        task.report(task.progress)
        time.sleep(_TICK)
    return over()


def _states(backend: Backend) -> dict[str, str]:
    return {v.uuid: v.state for v in backend.vms.summaries()}


Job = Callable[[Task], dict[str, Any]]
_OFF = ("shutoff", "suspended")


def prepare_start(backend: Backend, config: Config, folder: str) -> Job:
    vms = _checked(backend, config, folder)
    off = [v.vm for v in vms if v.vm.state in _OFF]
    linked = [vm.name for vm in off if backend.vms.linked_clones(vm.uuid)]
    if linked:
        raise ApiException(409, "vm.has_linked_clones", ", ".join(linked))

    def job(task: Task) -> dict[str, Any]:
        started: list[str] = []
        for name in _networks_off(backend, off):
            task.report(0, name)
            try:
                backend.networks.set_state(name, active=True, autostart=None)
            except Exception as exc:
                raise _failed(name, exc) from exc
        ranks, number = _ranks(vms), 0
        for position, rank in enumerate(ranks, 1):
            pause = 0
            for item in rank:
                task.report(number / len(vms), item.vm.name)
                number += 1
                # Read again: one of an earlier rank may have been started by hand.
                if _states(backend).get(item.vm.uuid) not in _OFF:
                    continue
                try:
                    backend.vms.power(item.vm.uuid, "start")
                except Exception as exc:
                    raise _failed(item.vm.name, exc) from exc
                started.append(item.vm.name)
                pause = max(pause, item.place.pause)
            if position < len(ranks):
                _wait(task, pause)
        return {"started": started}

    return job


def prepare_stop(backend: Backend, config: Config, folder: str) -> Job:
    """Asks each system to shut down; none is ever powered off from here."""
    vms = _checked(backend, config, folder)

    def job(task: Task) -> dict[str, Any]:
        stopped: list[str] = []
        done = 0
        for rank in reversed(_ranks(vms)):
            states = _states(backend)
            running = [v.vm for v in rank if states.get(v.vm.uuid) == "running"]
            for vm in running:
                task.report(done / len(vms), vm.name)
                try:
                    backend.vms.power(vm.uuid, "shutdown")
                except Exception as exc:
                    raise _failed(vm.name, exc) from exc

            def left(vms: list[VmEntry] = running) -> list[str]:
                now = _states(backend)
                return [v.name for v in vms if now.get(v.uuid) not in (*_OFF, None)]

            if not _wait(task, STOP_WAIT_S, lambda left=left: not left()):  # type: ignore[misc]
                raise ApiException(409, "lab.still_running", ", ".join(left()))
            stopped += [vm.name for vm in running]
            done += len(rank)
        return {"stopped": stopped}

    return job
