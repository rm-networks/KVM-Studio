"""How busy the processors of the host are, between two readings."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

# Two readings closer than this say nothing: the last figure is given again.
MIN_INTERVAL = 1.0
# Older than this, the last reading would average a period nobody looked at.
MAX_INTERVAL = 30.0
FIRST_SAMPLE = 0.25


class CpuMeter:
    def __init__(self, times: Callable[[], tuple[int, int]]) -> None:
        """times: (busy, total) time of all the processors since the start."""
        self._times = times
        self._lock = threading.Lock()
        self._last: tuple[float, int, int] | None = None
        self._percent = 0.0

    def percent(self) -> float:
        with self._lock:
            now = (time.monotonic(), *self._times())
            if self._last is None or now[0] - self._last[0] > MAX_INTERVAL:
                self._last = now
                time.sleep(FIRST_SAMPLE)
                now = (time.monotonic(), *self._times())
            elif now[0] - self._last[0] < MIN_INTERVAL:
                return self._percent
            elapsed = now[2] - self._last[2]
            if elapsed > 0:
                self._percent = 100 * max(0, now[1] - self._last[1]) / elapsed
            self._last = now
            return self._percent
