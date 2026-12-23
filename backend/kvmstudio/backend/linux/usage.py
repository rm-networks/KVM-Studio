"""What the host uses right now: processors, memory, and the disk the VMs are on."""

from __future__ import annotations

import os
from pathlib import Path

from ..common.cpu_meter import CpuMeter
from ..types import HostUsage

PROC = Path("/proc")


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
        self._cpu = CpuMeter(lambda: cpu_times((proc / "stat").read_text()))

    def cpu_percent(self) -> float:
        return self._cpu.percent()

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
