"""Files sent to a storage of a Proxmox VE server through its API."""

from __future__ import annotations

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
        on_part(min(1.0, done / size))

    name = stored_name(file.name)
    path = f"/nodes/{node}/storage/{storage}/upload"
    for pause in [*UPLOAD_PAUSES, None]:
        done = 0
        try:
            upid = client.upload(path, {"content": content}, file, on_sent, name=name)
            break
        except ApiException as exc:
            if exc.code != "pve.unreachable":
                raise
            if pause is None:
                raise ApiException(503, "pve.upload_cut", exc.detail) from exc
        for _ in range(pause):
            task.report(task.progress)  # raises once cancelled
            time.sleep(1)
    client.wait(upid, lambda: task.report(task.progress))
    return f"{storage}:{content}/{name}"
