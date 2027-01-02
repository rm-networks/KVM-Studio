"""Files sent to a storage of a Proxmox VE server through its API."""

from __future__ import annotations

import contextlib
import hashlib
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from ..errors import ApiException
from ..services.tasks import Task
from . import vms as remote
from .client import PveClient

Content = Literal["iso", "import", "vztmpl"]
# The server hangs up after five seconds without data: a busy disk, here or
# there, is enough. Seconds waited before each new attempt.
UPLOAD_PAUSES = [5, 15, 30, 60]


def stored_name(name: str) -> str:
    """The name Proxmox VE gives a file sent under this one."""
    return re.sub(r"[^-A-Za-z0-9_.]", "_", name)


def checksum(file: Path, task: Task) -> str:
    """SHA-1: it finds what a disk or a cable spoils, at twice the speed of SHA-256.

    It protects from nobody, and has not to: TLS does.
    """
    digest, done, size = hashlib.sha1(usedforsecurity=False), 0, file.stat().st_size
    with file.open("rb") as stream:
        while chunk := stream.read(4 * 1024 * 1024):
            digest.update(chunk)
            done += len(chunk)
            task.measure("checking", done, size)
            task.report(task.progress)
    return digest.hexdigest()


def check_room(
    client: PveClient, node: str, storage: str, size: int, *, direct: bool = False
) -> None:
    """Refuse a file the server cannot hold, before it fills its system disk.

    Unless it is sent directly, Proxmox VE receives it in /var/tmp, then copies it to
    the storage: twice the room is needed when both are on the same disk.
    """
    found = next((s for s in remote.storages(client, node) if s.name == storage), None)
    if found is None:
        return  # the server says why it refuses it
    rooms = [(found.free, size)]
    if not direct:
        # An account may not be allowed to see it.
        with contextlib.suppress(ApiException):
            disk = client.get(f"/nodes/{node}/status")["rootfs"]
            free = int(disk.get("avail", disk["total"] - disk["used"]))
            rooms.append((free, 2 * size if disk["total"] == found.total else size))
    for free, needed in rooms:
        if needed > free:
            detail = f"{needed} bytes needed, {free} bytes free on {node}"
            raise ApiException(409, "pve.no_space_there", detail)


def send_file(
    client: PveClient,
    task: Task,
    node: str,
    storage: str,
    content: Content,
    file: Path,
    on_part: Callable[[float], None],
) -> str:
    """Send file, trying again when the server hangs up; the volume it became."""
    size, done = file.stat().st_size or 1, 0

    def on_sent(count: int) -> None:
        nonlocal done
        done += count
        task.measure("sending", done, size)
        on_part(min(1.0, done / size))

    name = stored_name(file.name)
    path = f"/nodes/{node}/storage/{storage}/upload"
    # The server reads the file again once written and refuses it if it differs.
    fields = {
        "content": content,
        # In this order: the server reads the fields one after the other.
        "checksum-algorithm": "sha1",
        "checksum": checksum(file, task),
    }
    for pause in [*UPLOAD_PAUSES, None]:
        done = 0
        try:
            upid = client.upload(path, fields, file, on_sent, name=name)
            break
        except ApiException as exc:
            # A disk that cannot keep up: the server could not even start its own task.
            overloaded = "start worker failed" in exc.detail
            if exc.code != "pve.unreachable" and not overloaded:
                raise
            if pause is None:
                raise ApiException(503, "pve.upload_cut", exc.detail) from exc
        for _ in range(pause):
            task.report(task.progress)  # raises once cancelled
            time.sleep(1)
    task.enter("checking")
    client.wait(upid, lambda: task.report(task.progress))
    return f"{storage}:{content}/{name}"
