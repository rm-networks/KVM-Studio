"""The virtual machines KVM Studio knows, one JSON file each.

There is no libvirt on Windows to keep them. A file is written whole under a
temporary name, then renamed: a crash leaves the former version, never half
of a new one.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from ...names import is_file_name
from ..errors import Conflict, Invalid, NotFound
from ..types import BootKind, SharedFolder

VERSION = 1


@dataclass(slots=True)
class Disk:
    target: str
    bus: str
    path: str | None
    format: str = "raw"
    device: Literal["disk", "cdrom"] = "disk"
    # The backing files and their formats, top first. They were checked when the
    # disk was given to the VM: QEMU opens these, never what the image's header
    # says later.
    backing: list[tuple[str, str]] = field(default_factory=list)


@dataclass(slots=True)
class Card:
    mac: str
    network: str
    model: str
    connected: bool = True
    # 802.1Q: one VLAN the VM knows nothing of, or several whose tags it handles.
    vlans: list[int] = field(default_factory=list)


@dataclass(slots=True)
class SavedSnapshot:
    name: str
    description: str
    created: int
    state: str
    parent: str | None
    # The VM as it was: going back to the snapshot restores it too.
    machine: dict[str, Any] = field(default_factory=dict)
    # The name shown, when another one was given to it.
    label: str = ""


@dataclass(slots=True)
class Machine:
    """A virtual machine, as its next start will see it."""

    uuid: str
    name: str
    memory_mib: int
    vcpus: int
    # Versioned machine type: the same virtual hardware after a QEMU update.
    machine: str
    threads: int = 1  # of each core; vcpus counts them all
    video: str = "bochs"
    serial: bool = False
    nvram: str | None = None  # None: BIOS
    secure_boot: bool = False
    tpm: str | None = None  # the file that keeps its state
    disks: list[Disk] = field(default_factory=list)
    nics: list[Card] = field(default_factory=list)
    folders: list[SharedFolder] = field(default_factory=list)
    # Boot order: (kind, id) of the enabled devices.
    boot: list[tuple[BootKind, str]] = field(default_factory=list)
    boot_menu: bool = True
    on_reboot: str = "restart"
    on_crash: str = "destroy"
    clipboard: bool = True
    # The guest can run virtual machines of its own. A Windows does so by itself to protect
    # its kernel; it is then slower, and its memory cannot go into a snapshot.
    nested: bool = True
    autostart: bool = False
    notes: str = ""
    metadata: dict[str, str] = field(default_factory=dict)
    snapshots: list[SavedSnapshot] = field(default_factory=list)
    current_snapshot: str | None = None
    # Its memory, saved when KVM Studio closed: the next start gives it back.
    suspended: SavedSnapshot | None = None
    # Only while it runs, once a device came or went: the VM as QEMU was started,
    # and the slot of what was plugged since. A memory is only given back to a VM
    # that has everything at the same place.
    started: dict[str, Any] = field(default_factory=dict)
    slots: dict[str, str] = field(default_factory=dict)

    def moved(self) -> None:
        """A device is about to come or go in the running VM."""
        if not self.started:
            self.started = to_json(replace(self, snapshots=[]))

    def settled(self) -> Machine:
        """As its next start will see it: everything at its own place."""
        return replace(self, started={}, slots={})

    def drives(self, device: str) -> list[Disk]:
        return [d for d in self.disks if d.device == device]


def to_json(machine: Machine) -> dict[str, Any]:
    return {"version": VERSION, **asdict(machine)}


def from_json(data: dict[str, Any]) -> Machine:
    values = {k: v for k, v in data.items() if k in Machine.__dataclass_fields__}
    values["disks"] = [
        Disk(**{**d, "backing": [(path, fmt) for path, fmt in d.get("backing", [])]})
        for d in values.get("disks", [])
    ]
    values["nics"] = [Card(**n) for n in values.get("nics", [])]
    values["folders"] = [SharedFolder(**f) for f in values.get("folders", [])]
    values["boot"] = [(kind, name) for kind, name in values.get("boot", [])]
    values["snapshots"] = [SavedSnapshot(**s) for s in values.get("snapshots", [])]
    if values.get("suspended"):
        values["suspended"] = SavedSnapshot(**values["suspended"])
    return Machine(**values)


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".tmp")
    with partial.open("w", encoding="utf-8") as out:
        json.dump(data, out, indent=1, ensure_ascii=False)
        out.flush()
        os.fsync(out.fileno())
    os.replace(partial, path)


class Store:
    def __init__(
        self, folder: Path, on_change: Callable[[str, bool], None] = lambda _uuid, _removed: None
    ) -> None:
        self._folder = folder
        # Told the VM that changed, and whether it was removed.
        self.on_change = on_change
        self._lock = threading.RLock()

    def _path(self, uuid: str) -> Path:
        try:
            # Also keeps anything but an identifier out of the file name.
            return self._folder / f"{UUID(uuid)}.json"
        except ValueError:
            raise _missing(uuid) from None

    def all(self) -> list[Machine]:
        with self._lock:
            found = []
            for path in sorted(self._folder.glob("*.json")):
                # A file someone broke by hand must not hide the other VMs.
                with contextlib.suppress(OSError, ValueError, TypeError, KeyError):
                    found.append(from_json(json.loads(path.read_text(encoding="utf-8"))))
            return found

    def get(self, uuid: str) -> Machine:
        with self._lock:
            try:
                return from_json(json.loads(self._path(uuid).read_text(encoding="utf-8")))
            except FileNotFoundError:
                raise _missing(uuid) from None

    def add(self, machine: Machine) -> None:
        with self._lock:
            self.check_name(machine.name)
            write_json(self._path(machine.uuid), to_json(machine))
        self.on_change(machine.uuid, False)

    @contextlib.contextmanager
    def edit(self, uuid: str) -> Iterator[Machine]:
        """Change a VM; nothing is written when the change fails."""
        with self._lock:
            machine = self.get(uuid)
            yield machine
            write_json(self._path(uuid), to_json(machine))
        self.on_change(uuid, False)

    def remove(self, uuid: str) -> None:
        with self._lock:
            try:
                self._path(uuid).unlink()
            except FileNotFoundError:
                raise _missing(uuid) from None
        self.on_change(uuid, True)

    def check_name(self, name: str, uuid: str | None = None) -> None:
        """Windows file names ignore case, and so do the names of VMs."""
        if not is_file_name(name, windows=True):
            raise Invalid("vm.bad_name", f"invalid name: {name}")
        if any(m.name.casefold() == name.casefold() and m.uuid != uuid for m in self.all()):
            raise Conflict("vm.exists", f"{name} already exists")


def _missing(uuid: str) -> NotFound:
    return NotFound("libvirt.no_domain", f"no virtual machine {uuid}")
