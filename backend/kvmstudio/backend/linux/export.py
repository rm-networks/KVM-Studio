"""What an OVA export needs to know about a libvirt VM (F-86)."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import libvirt

from ...paths import resolve
from ...services.tasks import Task
from ..common import ova, ovf, qemu_img
from ..errors import Conflict, Denied, Invalid
from ..profiles import PROFILES
from ..types import ExportFormat, Keep, Kept
from . import domain_xml, hardware, live_copy, options
from .connection import LibvirtConnection


def prepare(
    conn: LibvirtConnection,
    uuid: str,
    dest: Path,
    *,
    live: bool = False,
    fmt: ExportFormat = "ova",
    keep: Keep | None = None,
) -> Callable[[Task], dict[str, Any]]:
    def op(c: libvirt.virConnect) -> tuple[str, bool]:
        dom = c.lookupByUUIDString(uuid)
        return dom.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE), bool(dom.isActive())

    xml, active = conn.run(op)
    if active and not live:
        raise Conflict("vm.not_shut_off", "Power the virtual machine off first")
    sources: list[ova.Source] = []
    copied: list[live_copy.LiveDisk] = []
    others: list[str] = []
    for disk in domain_xml.disks(xml):
        if disk.device != "disk" or not disk.path:
            others.append(disk.target)
            continue
        if disk.source_type != "file":
            raise Invalid("clone.unsupported_disk", f"{disk.target} is not a file")
        path = resolve(disk.path)
        info = qemu_img.image_info(path, disk.format)
        if info is None or not os.access(path, os.R_OK):
            raise Denied("clone.unreadable_disk", f"Cannot read {path}")
        sources.append(ova.Source(path, disk.format, int(info["virtual-size"])))
        copied.append(live_copy.LiveDisk(disk.target, path, sources[-1].capacity))
    ova.check_free(dest, fmt, sources)
    hw = hardware.read(xml, active)
    opts = options.read(xml, active=active, autostart=False)
    profile = PROFILES.get(opts.profile or "other", PROFILES["other"])

    def describe(disks: list[ovf.OvfDisk], kept: Kept | None) -> bytes:
        return ovf.build(
            ovf.OvfVm(
                name=opts.name,
                family=profile.family,
                vcpus=hw.vcpus,
                memory_mib=hw.memory_mib,
                uefi=opts.firmware == "uefi",
                secure_boot=opts.secure_boot,
                disks=disks,
                networks=[n.network or "default" for n in hw.nics],
                notes=opts.notes,
            ),
            kept,
        )

    def job(task: Task) -> dict[str, Any]:
        if not active or not copied:
            return ova.write(task, opts.name, sources, describe, dest, fmt, keep)
        with live_copy.copies(conn, uuid, copied, others, task) as made:
            frozen = [
                ova.Source(path, "qcow2", source.capacity)
                for path, source in zip(made, sources, strict=True)
            ]
            return ova.write(task, opts.name, frozen, describe, dest, fmt, keep)

    return job
