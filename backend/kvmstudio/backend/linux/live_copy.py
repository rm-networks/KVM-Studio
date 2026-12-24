"""Copies of the disks of a running VM, all as they were at one instant.

libvirt's own backup job: QEMU keeps the old content of what the VM writes
meanwhile, so the VM goes on working and nothing of its definition changes.
The guest agent, where it answers, first has the file systems written down;
without it the copy is what a power cut would have left.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import libvirt
from lxml import etree

from ...services.tasks import Task
from ..common import qemu_img
from ..errors import Conflict, Failed
from .connection import LibvirtConnection

# Left free on the disk of the VM, which is still writing on it.
KEEP_FREE = 2 * 1024**3
_POLL_S = 0.5


@dataclass(frozen=True, slots=True)
class LiveDisk:
    target: str
    path: Path
    capacity: int


def _description(disks: list[LiveDisk], others: list[str], copies: list[Path]) -> str:
    root = etree.Element("domainbackup", mode="push")
    listed = etree.SubElement(root, "disks")
    for disk, copy in zip(disks, copies, strict=True):
        node = etree.SubElement(listed, "disk", name=disk.target, type="file", backup="yes")
        etree.SubElement(node, "driver", type="qcow2")
        etree.SubElement(node, "target", file=str(copy))
    for target in others:
        etree.SubElement(listed, "disk", name=target, backup="no")
    return etree.tostring(root).decode()


def _begin(dom: libvirt.virDomain, xml: str) -> None:
    frozen = False
    with contextlib.suppress(libvirt.libvirtError):  # no agent
        dom.fsFreeze()
        frozen = True
    try:
        dom.backupBegin(xml, None, libvirt.VIR_DOMAIN_BACKUP_BEGIN_REUSE_EXTERNAL)
    finally:
        if frozen:
            with contextlib.suppress(libvirt.libvirtError):
                dom.fsThaw()


def _follow(dom: libvirt.virDomain, task: Task) -> None:
    try:
        while True:
            stats = dom.jobStats()
            if stats.get("type", 0) == libvirt.VIR_DOMAIN_JOB_NONE:
                break
            done, total = int(stats.get("disk_processed", 0)), int(stats.get("disk_total", 0))
            task.measure("copying", done, total or None)
            task.report(0)
            time.sleep(_POLL_S)
    except BaseException:
        with contextlib.suppress(libvirt.libvirtError):
            dom.abortJob()
            for _ in range(40):  # QEMU lets go of the copies before they are removed
                if dom.jobStats().get("type", 0) == libvirt.VIR_DOMAIN_JOB_NONE:
                    break
                time.sleep(0.25)
        raise
    ended = dom.jobStats(libvirt.VIR_DOMAIN_JOB_STATS_COMPLETED)
    if ended.get("type") != libvirt.VIR_DOMAIN_JOB_COMPLETED or not ended.get("success", True):
        raise Failed("backup.failed", str(ended.get("errmsg") or "the copy was interrupted"))


@contextmanager
def copies(
    conn: LibvirtConnection, uuid: str, disks: list[LiveDisk], others: list[str], task: Task
) -> Iterator[list[Path]]:
    """The copies, in a folder next to the disks that goes with them at the end."""
    parent = disks[0].path.parent
    needed = sum(os.stat(d.path).st_blocks * 512 for d in disks)
    free = shutil.disk_usage(parent).free
    if free < needed + KEEP_FREE:
        raise Conflict("backup.no_space", f"{needed} bytes to copy, {free} bytes free")
    work = Path(tempfile.mkdtemp(prefix=".backup-", dir=parent))
    try:
        task.leftovers.add_folder(work)
        work.chmod(0o711)  # QEMU may run under another account
        made = [work / f"{i}.qcow2" for i, _disk in enumerate(disks)]
        for disk, copy in zip(disks, made, strict=True):
            qemu_img.create_sized(copy, disk.capacity)
        dom = conn.run(lambda c: c.lookupByUUIDString(uuid))
        conn.run(lambda _c: _begin(dom, _description(disks, others, made)))
        _follow(dom, task)
        yield made
    finally:
        shutil.rmtree(work, ignore_errors=True)
