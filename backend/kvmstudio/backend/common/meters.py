"""How busy the host is, between two readings of its counters."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Generic, TypeVar

# Two readings closer than this say nothing: the last figure is given again.
MIN_INTERVAL = 1.0
# Older than this, the last reading would average a period nobody looked at.
MAX_INTERVAL = 30.0
FIRST_SAMPLE = 0.25

T = TypeVar("T")
# Bytes received and sent by each network card since the start.
Traffic = dict[str, tuple[int, int]]


class _Readings(Generic[T]):
    def __init__(self, read: Callable[[], T]) -> None:
        self._read = read
        self._last: tuple[float, T] | None = None

    def pair(self) -> tuple[float, T, T] | None:
        """Seconds between two readings, and both; None when the last one is too recent."""
        now = (time.monotonic(), self._read())
        if self._last is None or now[0] - self._last[0] > MAX_INTERVAL:
            self._last = now
            time.sleep(FIRST_SAMPLE)
            now = (time.monotonic(), self._read())
        elif now[0] - self._last[0] < MIN_INTERVAL:
            return None
        before, self._last = self._last, now
        return now[0] - before[0], before[1], now[1]


class CpuMeter:
    def __init__(self, times: Callable[[], tuple[int, int]]) -> None:
        """times: (busy, total) time of all the processors since the start."""
        self._readings = _Readings(times)
        self._lock = threading.Lock()
        self._percent = 0.0

    def percent(self) -> float:
        with self._lock:
            pair = self._readings.pair()
            if pair is not None:
                _seconds, before, now = pair
                if (elapsed := now[1] - before[1]) > 0:
                    self._percent = 100 * max(0, now[0] - before[0]) / elapsed
            return self._percent


class NetworkMeter:
    def __init__(self, traffic: Callable[[], Traffic]) -> None:
        self._readings = _Readings(traffic)
        self._lock = threading.Lock()
        self._rates: tuple[int, int] | None = None

    def rates(self) -> tuple[int, int] | None:
        """Bytes received and sent a second; None without a network card."""
        with self._lock:
            pair = self._readings.pair()
            if pair is not None:
                seconds, before, now = pair
                # A card plugged in meanwhile comes with all it carried before.
                known = [(before[name], now[name]) for name in now if name in before]
                self._rates = (
                    (
                        int(sum(max(0, b[0] - a[0]) for a, b in known) / seconds),
                        int(sum(max(0, b[1] - a[1]) for a, b in known) / seconds),
                    )
                    if known and seconds > 0
                    else None
                )
            return self._rates
