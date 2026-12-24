"""How long a copy insists on a server that no longer answers."""

from __future__ import annotations

import time

from ..errors import ApiException
from .tasks import Task

# A connection that breaks is tried again for this long, as long as nothing comes.
PATIENCE_S = 120.0
RETRY_S = 2.0
UNREACHABLE = "pve.unreachable"


class Patience:
    """Counts from the last thing that went through."""

    def __init__(self, task: Task) -> None:
        self._task = task
        self._since = time.monotonic()

    def went_on(self) -> None:
        self._since = time.monotonic()

    def wait(self, exc: ApiException) -> None:
        """Raises exc when it is no broken connection, or has lasted too long."""
        if exc.code != UNREACHABLE or time.monotonic() - self._since > PATIENCE_S:
            raise exc
        self._task.cancel.wait(RETRY_S)
        self._task.report(self._task.progress)  # ends here when it was cancelled
