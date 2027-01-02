"""The file systems of a guest, held still by its agent while a copy of its disks begins."""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager

# Past this, the copy begins without it: it is what a power cut would have left.
_WAIT_S = 60.0


@contextmanager
def held_still(
    freeze: Callable[[], object], thaw: Callable[[], object], *refused: type[Exception]
) -> Iterator[None]:
    """The agent is asked apart: a guest slow to answer holds neither the copy nor what is told
    of it. What it freezes, even late, is always let go.

    refused: what both raise when no agent answers.
    """
    frozen, begun = threading.Event(), threading.Event()

    def hold() -> None:
        try:
            freeze()
        except refused:
            return
        finally:
            frozen.set()
        begun.wait()
        with contextlib.suppress(*refused):
            thaw()

    threading.Thread(target=hold, name="guest-freeze", daemon=True).start()
    frozen.wait(_WAIT_S)
    try:
        yield
    finally:
        begun.set()
