"""How long a copy insists on a server that no longer answers."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from ..backend.errors import BackendError

if TYPE_CHECKING:
    from .tasks import Task

# A connection that breaks is tried again for this long, as long as nothing comes.
PATIENCE_S = 120.0
# The same when nothing waits for the copy: a server takes minutes to restart.
RESTART_S = 600.0
RETRY_S = 2.0
UNREACHABLE = "pve.unreachable"
# The other end is gone, and may come back: a server, or the guest that restarts.
LOST = (UNREACHABLE, "guest.no_agent")


# A copy stopped by one of these can be taken up later.
RESUMABLE = (*LOST, "pve.upload_cut")


def is_lost(exc: BaseException) -> bool:
    return isinstance(exc, BackendError) and exc.code in LOST


class Patience:
    """Counts from the first failure after the last thing that went through.

    Not from that thing itself: a connection may have had nothing to do for long.
    """

    def __init__(self, task: Task, seconds: float | None = None) -> None:
        self._task = task
        self._seconds = PATIENCE_S if seconds is None else seconds
        self._since: float | None = None

    def went_on(self) -> None:
        self._since = None

    def wait(self, exc: BackendError) -> None:
        """Raises exc when it is no broken connection, or has lasted too long."""
        now = time.monotonic()
        if self._since is None:
            self._since = now
        if not is_lost(exc) or now - self._since >= self._seconds:
            raise exc
        self._task.cancel.wait(RETRY_S)
        self._task.report(self._task.progress)  # ends here when it was cancelled
