"""What the host uses right now: processors, memory, network, and the disk the VMs are on."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path

from ..common.meters import CpuMeter, NetworkMeter, Traffic
from ..types import HostUsage, Processor

PROC = Path("/proc")
SYS = Path("/sys")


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


def processor(proc: Path = PROC, sys: Path = SYS) -> Processor:
    """Its model, its cores and its threads; those that are switched off do not count."""
    model = ""
    with contextlib.suppress(OSError):
        for line in (proc / "cpuinfo").read_text(errors="replace").splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "model name":
                model = " ".join(value.split())
                break
    siblings = []
    for file in (sys / "devices/system/cpu").glob("cpu[0-9]*/topology/thread_siblings_list"):
        with contextlib.suppress(OSError):
            siblings.append(file.read_text().strip())
    # The threads of a core all give the same list.
    if siblings:
        return Processor(model, len(set(siblings)), len(siblings))
    return Processor(model, None, os.cpu_count())


def traffic(proc: Path = PROC, sys: Path = SYS) -> Traffic:
    """What the network cards carried. Bridges, bonds and the cards of VMs would count
    the same bytes again: only what has a device behind it is read."""
    found = {}
    for line in (proc / "net/dev").read_text().splitlines()[2:]:
        name, _, rest = line.partition(":")
        name, fields = name.strip(), rest.split()
        if (sys / "class/net" / name / "device").exists():
            found[name] = (int(fields[0]), int(fields[8]))
    return found


class UsageMeter:
    def __init__(self, proc: Path = PROC, sys: Path = SYS) -> None:
        self._proc = proc
        self._cpu = CpuMeter(lambda: cpu_times((proc / "stat").read_text()))
        self._network = NetworkMeter(lambda: traffic(proc, sys))
        self._processor = processor(proc, sys)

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
            processor=self._processor,
            network=self._network.rates(),
            uptime=int(float((self._proc / "uptime").read_text().split()[0])),
        )
