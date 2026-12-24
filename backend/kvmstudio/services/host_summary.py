"""How busy this computer is, for who drives it from another KVM Studio."""

from __future__ import annotations

import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from ..backend.protocol import Backend
from ..backend.types import HostUsage
from ..config import Config
from ..paths import library_root


@dataclass(frozen=True, slots=True)
class Room:
    """A place KVM Studio uses, by its name: a guest never sees where it is."""

    name: str
    used: int
    total: int


def usage(backend: Backend) -> HostUsage:
    """The disk is the one of the system."""
    return backend.platform.usage(Path(Path(sys.prefix).anchor))


def rooms(config: Config) -> list[Room]:
    root = library_root(config)
    places = [(root.parent.name, root)] if root is not None else []
    found = []
    for name, folder in [*places, *((i.name, i.path) for i in config.iso_libraries)]:
        try:
            disk = shutil.disk_usage(folder)
        except OSError:
            continue  # a share that is not there, or a disk unplugged
        found.append(Room(name, disk.used, disk.total))
    return sorted(found, key=lambda r: r.name.lower())
