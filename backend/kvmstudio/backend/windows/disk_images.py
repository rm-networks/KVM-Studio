"""Formats and backing chains of the disks given to a VM.

The format of a disk already used by a VM is the one its definition says;
otherwise its name decides. A raw disk is written freely by its guest, so what
a file contains never decides how it is opened.
"""

from __future__ import annotations

import logging
from pathlib import Path

from ... import rules
from ...config import Config
from ...paths import resolve
from ..common import qemu_img
from ..errors import Invalid
from .store import Store

log = logging.getLogger(__name__)


def owners(store: Store, path: Path) -> set[str]:
    """The VMs that have this file as a disk."""
    return {
        m.uuid
        for m in store.all()
        for d in m.drives("disk")
        if d.path and resolve(d.path) == resolve(path)
    }


def format_of(store: Store, path: Path) -> str:
    for machine in store.all():
        for disk in machine.drives("disk"):
            if disk.path and resolve(disk.path) == resolve(path):
                return disk.format
    return qemu_img.format_from_name(path)


def checked_chain(path: Path, fmt: str, config: Config, *, confined: bool) -> list[tuple[str, str]]:
    """The backing files of a disk about to be used or copied, allowed for this person."""
    stop = rules.chain_stop(config, confined=confined)
    chain = qemu_img.backing_chain(path, fmt, stop, qemu_img.PATIENT)
    if chain is None:
        raise Invalid("disk.unreadable_image", f"{path} is not a readable {fmt} image")
    names = [name for name, _fmt in chain]
    if names:
        log.info("disk %s is based on %s", path, " -> ".join(names))
    rules.backing_chain(path, names, config, confined=confined)
    return chain
