"""Host memory taken by the running VMs, and the warning past the limit of Preferences.

The figure is the memory the VMs really hold on the host, not what they were
given: libvirt reads the resident size of each QEMU process (balloon.rss, from
/proc/<pid>/stat), all domains in one call. A VM backed by huge pages holds
them from the start and outside that figure: it counts in full. Without
balloon.rss, the QEMU process is looked for in /proc; a VM found nowhere
counts for nothing.
"""

from __future__ import annotations

from pathlib import Path

import libvirt
from lxml import etree

from ...services.memory_watch import KIB


def _hugepages(dom: libvirt.virDomain) -> bool:
    root = etree.fromstring(dom.XMLDesc(0).encode())
    return root.find("memoryBacking/hugepages") is not None


def _proc_rss(name: str, proc: Path = Path("/proc")) -> int | None:
    """Resident size in bytes of the QEMU process of this domain, if it can be read."""
    # QEMU started by libvirt: -name guest=<name>,debug-threads=on
    wanted = f"guest={name}".encode()
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            args = (entry / "cmdline").read_bytes().split(b"\0")
            if not any(a == wanted or a.startswith(wanted + b",") for a in args):
                continue
            for line in (entry / "status").read_text().splitlines():
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * KIB
        except (OSError, ValueError, IndexError):
            continue
    return None


def used_by_vms(conn: libvirt.virConnect) -> int:
    """Bytes held on the host by every running domain, KVM Studio's or not."""
    total = 0
    records = conn.getAllDomainStats(
        libvirt.VIR_DOMAIN_STATS_BALLOON, libvirt.VIR_CONNECT_GET_ALL_DOMAINS_STATS_ACTIVE
    )
    for dom, stats in records:
        try:
            if _hugepages(dom):
                total += int(stats.get("balloon.current") or dom.info()[2]) * KIB
            elif "balloon.rss" in stats:
                total += int(stats["balloon.rss"]) * KIB
            else:
                total += _proc_rss(dom.name()) or 0
        except libvirt.libvirtError:
            # Stopped between the two calls.
            continue
    return total
