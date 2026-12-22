"""What the host uses right now: processors, memory, and the disk the VMs are on."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

from ..types import HostUsage

PROC = Path("/proc")
# Two readings closer than this say nothing: the last figure is given again.
MIN_INTERVAL = 1.0
# Older than this, the last reading would average a period nobody looked at.
MAX_INTERVAL = 30.0
FIRST_SAMPLE = 0.25


def cpu_times(stat: str) -> tuple[int, int]:
    """(busy, total) ticks of all the processors, from the text of /proc/stat."""
    fields = [int(v) for v in stat.splitlines()[0].split()[1:9]]
    # user nice system idle iowait irq softirq steal; the guests are in user already.
    total = sum(fields)
    return total - fields[3] - fields[4], total


def memory(meminfo: str) -> tuple[int, int]:
    """(used, total) bytes; the cache the kernel gives back on demand is not used."""
    values = {}
    for line in meminfo.splitlines():
        key, _, rest = line.partition(":")
        values[key] = int(rest.split()[0]) * 1024
    total = values["MemTotal"]
    return total - values["MemAvailable"], total


class UsageMeter:
    def __init__(self, proc: Path = PROC) -> None:
        self._proc = proc
        self._lock = threading.Lock()
        self._last: tuple[float, int, int] | None = None
        self._percent = 0.0

    def _read(self) -> tuple[float, int, int]:
        busy, total = cpu_times((self._proc / "stat").read_text())
        return time.monotonic(), busy, total

    def cpu_percent(self) -> float:
        with self._lock:
            now = self._read()
            if self._last is None or now[0] - self._last[0] > MAX_INTERVAL:
                self._last = now
                time.sleep(FIRST_SAMPLE)
                now = self._read()
            elif now[0] - self._last[0] < MIN_INTERVAL:
                return self._percent
            elapsed = now[2] - self._last[2]
            if elapsed > 0:
                self._percent = 100 * max(0, now[1] - self._last[1]) / elapsed
            self._last = now
            return self._percent

    def usage(self, folder: Path) -> HostUsage:
        used, total = memory((self._proc / "meminfo").read_text())
        disk = os.statvfs(folder)
        return HostUsage(
            cpu_percent=round(self.cpu_percent(), 1),
            memory_used=used,
            memory_total=total,
            # Like df: what is left to a user, not to root.
            disk_used=(disk.f_blocks - disk.f_bfree) * disk.f_frsize,
            disk_total=(disk.f_blocks - disk.f_bfree + disk.f_bavail) * disk.f_frsize,
        )
