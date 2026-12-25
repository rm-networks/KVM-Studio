"""Copies of the disks of a running VM, all as they were at one instant.

QEMU makes them itself: it keeps the old content of what the VM writes
meanwhile. The guest agent, where it answers, first has the file systems
written down; without it the copy is what a power cut would have left.
"""

from __future__ import annotations

import contextlib
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ...services.tasks import Task
from ..common.live_space import empty_images
from ..errors import BackendError, Failed
from . import agent
from .command import node_name

if TYPE_CHECKING:
    from .runtime import Runtime

_NODE = "copy-"
_POLL_S = 0.5
_FREEZE_S = 30.0


def _begin(runtime: Runtime, uuid: str, actions: list[dict[str, Any]]) -> None:
    channel, frozen = runtime.sockets(uuid).agent, False
    with contextlib.suppress(agent.AgentError):
        agent.ask(channel, "guest-fsfreeze-freeze", timeout=_FREEZE_S)
        frozen = True
    try:
        # One transaction: every disk is copied as it is at the same instant.
        runtime.execute(uuid, "transaction", actions=actions)
    finally:
        if frozen:
            with contextlib.suppress(agent.AgentError):
                agent.ask(channel, "guest-fsfreeze-thaw", timeout=_FREEZE_S)


def _follow(runtime: Runtime, uuid: str, names: set[str], task: Task) -> None:
    while True:
        jobs = [j for j in runtime.execute(uuid, "query-jobs") if j["id"] in names]
        total = sum(int(j["total-progress"]) for j in jobs)
        task.measure("copying", sum(int(j["current-progress"]) for j in jobs), total or None)
        task.report(0)
        if all(j["status"] == "concluded" for j in jobs):
            if error := next((j["error"] for j in jobs if j.get("error")), None):
                raise Failed("backup.failed", str(error))
            return
        time.sleep(_POLL_S)


def _let_go(runtime: Runtime, uuid: str, names: set[str], nodes: list[str]) -> None:
    """Ends the jobs still there: the copies cannot be removed while QEMU holds them."""
    with contextlib.suppress(BackendError):
        for _ in range(40):
            jobs = [j for j in runtime.execute(uuid, "query-jobs") if j["id"] in names]
            if not jobs:
                break
            for job in jobs:
                over = job["status"] == "concluded"
                with contextlib.suppress(BackendError):
                    runtime.execute(uuid, "job-dismiss" if over else "job-cancel", id=job["id"])
            time.sleep(0.05)
    for node in nodes:
        with contextlib.suppress(BackendError):
            runtime.execute(uuid, "blockdev-del", **{"node-name": node})


def drop_cut(runtime: Runtime, uuid: str) -> None:
    """Ends the copy a KVM Studio that is gone was making: QEMU goes on with it, holds
    its files, and would refuse the next one."""
    with contextlib.suppress(BackendError):
        named = [str(n["node-name"]) for n in runtime.execute(uuid, "query-named-block-nodes")]
        nodes = [name for name in named if name.startswith(_NODE)]
        if nodes:
            _let_go(runtime, uuid, set(nodes), nodes)


@contextmanager
def copies(
    runtime: Runtime, uuid: str, disks: list[tuple[str, Path, int]], task: Task
) -> Iterator[list[Path]]:
    """The copies of these disks: target, file and size of each."""
    with empty_images([(path, size) for _target, path, size in disks], task) as made:
        nodes = [f"{_NODE}{number}" for number in range(len(disks))]
        actions = []
        for node, (target, _path, _size) in zip(nodes, disks, strict=True):
            actions.append(
                {
                    "type": "blockdev-backup",
                    "data": {
                        "job-id": node,
                        "device": node_name(target),
                        "target": node,
                        "sync": "full",
                        "auto-dismiss": False,
                    },
                }
            )
        try:
            for node, copy in zip(nodes, made, strict=True):
                runtime.execute(
                    uuid,
                    "blockdev-add",
                    **{
                        "driver": "qcow2",
                        "node-name": node,
                        "file": {"driver": "file", "filename": str(copy)},
                    },
                )
            _begin(runtime, uuid, actions)
            _follow(runtime, uuid, set(nodes), task)
        finally:
            _let_go(runtime, uuid, set(nodes), nodes)
        yield made
