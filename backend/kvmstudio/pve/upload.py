"""Files sent to a storage of a Proxmox VE server through its API."""

from __future__ import annotations

import hashlib
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from ..errors import ApiException
from ..services.tasks import Task
from .client import PveClient

Content = Literal["iso", "import"]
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
            if exc.code != "pve.unreachable":
                raise
            if pause is None:
                raise ApiException(503, "pve.upload_cut", exc.detail) from exc
        for _ in range(pause):
            task.report(task.progress)  # raises once cancelled
            time.sleep(1)
    task.enter("checking")
    client.wait(upid, lambda: task.report(task.progress))
    return f"{storage}:{content}/{name}"
