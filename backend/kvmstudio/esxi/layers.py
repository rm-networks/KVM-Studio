"""Reads the disks of an ESXi VM as they are, and as they were in its snapshots.

A disk is a file, then one more for each snapshot, with what was written since.
The server hands none of them out while the VM runs, but copies those that no
longer change: such a copy is read while the VM goes on. Once the VM is off, only
the files written since are.
"""

from __future__ import annotations

import contextlib
import re
import secrets
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from pathlib import Path

from ..backend import Backend
from ..errors import ApiException
from ..pve.hardware import RemoteHardware
from ..pve.vms import RemoteVm
from ..services import follow, nbd
from ..services.tasks import Task
from ..services.unfinished import Leftovers, Sent
from . import files, host, vms
from .client import EsxiClient, file_path, kind_of, number, text

_SECTOR_AT = 48
_TEMPORARY = "kvmstudio-move"
_Rows = list[tuple[follow.State, str | None]]
_EXTENT = re.compile(r'^RW (\d+) (\w+) "([^"/]+)"', re.MULTILINE)


class _Plain:
    """A file of a datastore that holds a whole disk."""

    def __init__(self, client: EsxiClient, datastore: str, path: str, size: int) -> None:
        self._client, self._where, self.size = client, file_path(datastore, path), size
        self._at = -1
        self._parts: Iterator[bytes] = iter(())
        self._held = b""

    def blocks(self) -> Iterator[tuple[int, bool]]:
        return ((n, True) for n in range(-(-self.size // nbd.BLOCK)))

    def read(self, at: int, count: int) -> bytes:
        """One request for all that follows, as long as what is read does."""
        if at != self._at:
            self._parts, self._held = self._client.fetch(self._where, at), b""
        self._at = -1
        found = bytearray(self._held)
        try:
            while len(found) < count:
                found += next(self._parts)
        except StopIteration:
            raise nbd.Lost("the server ended the file too soon") from None
        except ApiException as exc:
            raise nbd.Lost(exc.detail) from exc
        self._at, self._held = at + count, bytes(found[count:])
        return bytes(found[:count])

    def close(self) -> None:
        self._parts, self._at = iter(()), -1


def _readable(delta: Path) -> None:
    """ESXi 9 writes the size of its sectors where QEMU expects nothing, and stops there."""
    with delta.open("r+b") as file:
        file.seek(_SECTOR_AT)
        if file.read(8) == (512).to_bytes(8, "little"):
            file.seek(_SECTOR_AT)
            file.write(bytes(8))


def _disk(config: ET.Element, disk: int) -> ET.Element:
    return [d for d in config.findall("hardware/device") if kind_of(d) == "VirtualDisk"][disk]


def _chain(device: ET.Element) -> list[str]:
    """The files of a disk, the oldest first."""
    chain: list[str] = []
    backing = device.find("backing")
    while backing is not None:
        chain.insert(0, text(backing, "fileName"))
        backing = backing.find("parent")
    return chain


def _snapshots(client: EsxiClient, vm: RemoteVm) -> tuple[_Rows, str | None]:
    """Each one with the key of its parent, and the key of the current one."""
    tree = client.get(vms.vm_ref(vm), "snapshot").get("snapshot")
    rows: list[tuple[follow.State, str | None]] = []

    def walk(found: list[ET.Element], parent: str | None) -> None:
        for row in found:
            key = text(row, "snapshot")
            memory = text(row, "state") == "poweredOn"
            state = follow.State(key, text(row, "name"), text(row, "description"), memory)
            rows.append((state, parent))
            walk(row.findall("childSnapshotList"), key)

    if tree is None:
        return [], None
    walk(tree.findall("rootSnapshotList"), None)
    return rows, text(tree, "currentSnapshot")


class _Layers:
    def __init__(self, client: EsxiClient, backend: Backend, vm: RemoteVm, used: int) -> None:
        self._client, self._backend, self._vm, self._used = client, backend, vm, used
        # Disk -> its files already read.
        self._read: dict[int, set[str]] = {}
        self._frozen = ""
        self._left: Leftovers | None = None
        self.feed: follow.Feed | None = None

    def _config(self, snapshot: str) -> ET.Element:
        if snapshot:
            return self._client.value(("VirtualMachineSnapshot", snapshot), "config")
        return self._client.value(vms.vm_ref(self._vm), "config")

    def state(self) -> str:
        return vms.find(self._client, self._vm.vmid).state

    def _freeze(self, task: Task) -> str:
        """A snapshot of now: what it holds no longer changes."""
        if not self._frozen:
            name = f"{_TEMPORARY}-{secrets.token_hex(3)}"
            self._left, client = task.leftovers, self._client
            taken = Sent(client.host, client.port, "", f"snapshot:{self._vm.vmid}:{name}")
            self._left.add_sent(taken)
            vms.take_snapshot(self._client, self._vm, name, follow.UNFINISHED, memory=False)
            self._frozen = name
        rows, _ = _snapshots(self._client, self._vm)
        return next(state.key for state, _ in rows if state.name == self._frozen)

    def release(self) -> None:
        if self._frozen:
            vms.on_snapshot(self._client, self._vm, self._frozen, "delete")
            if self._left is not None:
                self._left.removed(f"snapshot:{self._vm.vmid}:{self._frozen}")
            self._frozen = ""

    @contextlib.contextmanager
    def read(self, disk: int, snapshot: str, task: Task) -> Iterator[list[follow.Layer]]:
        seen = self._read.setdefault(disk, set())
        running = self.state() == "running"
        if running and not snapshot:
            snapshot = self._freeze(task)
        device = _disk(self._config(snapshot), disk)
        chain, size = _chain(device), number(device, "capacityInKB") * 1024
        # None of it is in use once the VM is off.
        with contextlib.ExitStack() as held:
            if running:
                yield [held.enter_context(self._copied(chain[-1], size, task))]
            else:
                new = [file for file in chain if file not in seen]
                yield [
                    held.enter_context(self._layer(file, f"{disk}-{i}", task))
                    for i, file in enumerate(new)
                ]
        seen.update(chain)

    @contextlib.contextmanager
    def _copied(self, file: str, size: int, task: Task) -> Iterator[follow.Layer]:
        datastore = file.removeprefix("[").partition("] ")[0]
        host.check_room(self._client, datastore, self._used)
        folder = f"[{datastore}] kvmstudio-{secrets.token_hex(6)}"
        sent = Sent(self._client.host, self._client.port, "", f"dir:{folder}")
        task.leftovers.add_sent(sent)
        try:
            files.make_folder(self._client, folder)

            # An hour for a large disk: how far it is shows that it goes on.
            def tell(part: float) -> None:
                task.report(task.progress)
                task.enter("snapshot", int(part * size), size)

            tell(0)
            copy = f"{folder}/disk.vmdk"
            files.copy_disk(self._client, file, copy, tell)
            with self._layer(copy, "copy", task) as layer:
                yield layer
        finally:
            with contextlib.suppress(ApiException):
                files.delete(self._client, folder)
                task.leftovers.removed(sent.volume)

    @contextlib.contextmanager
    def _layer(self, file: str, name: str, task: Task) -> Iterator[follow.Layer]:
        datastore, _, path = file.removeprefix("[").partition("] ")
        folder = path.rpartition("/")[0]
        about = b"".join(self._client.fetch(file_path(datastore, path))).decode(errors="replace")
        extents = _EXTENT.findall(about)
        if len(extents) != 1 or extents[0][1] not in ("VMFS", "SESPARSE", "VMFSSPARSE"):
            raise ApiException(409, "pve.unsupported_disk", f"{file} cannot be read")
        sectors, kind, data = extents[0]
        if kind == "VMFS":
            size = int(sectors) * 512
            yield follow.Layer(lambda: _Plain(self._client, datastore, f"{folder}/{data}", size))
            return
        work = self.feed.work if self.feed else Path()
        local = work / f"{name}-{secrets.token_hex(3)}.vmdk"
        raw = local.with_suffix(".data")
        try:
            done = 0
            with raw.open("wb") as out:
                for part in self._client.fetch(file_path(datastore, f"{folder}/{data}")):
                    out.write(part)
                    done += len(part)
                    task.measure("receiving", done)
            _readable(raw)
            # Alone: what it does not hold is what was there before.
            about = re.sub(r"^parentCID=.*$", "parentCID=ffffffff", about, flags=re.MULTILINE)
            about = re.sub(r"^parentFileNameHint=.*\n", "", about, flags=re.MULTILINE)
            local.write_text(about.replace(f'"{data}"', f'"{raw.name}"'), encoding="utf-8")
            parts = self._backend.storage.written_parts(local, "vmdk")
            with self._backend.storage.serve(local, "vmdk") as socket:
                yield follow.Layer(follow.at(socket), parts)
        finally:
            local.unlink(missing_ok=True)
            raw.unlink(missing_ok=True)


def feed(
    client: EsxiClient,
    backend: Backend,
    vm: RemoteVm,
    hardware: RemoteHardware,
    used: int,
    *,
    live: bool,
    snapshots: bool,
) -> follow.Feed:
    disks = _Layers(client, backend, vm, used)
    states, left = follow.lineage(*_snapshots(client, vm)) if snapshots else ([], 0)
    disks.feed = follow.Feed(
        states=states,
        left=left,
        running=live and vm.state == "running",
        read=disks.read,
        state=disks.state,
        shut_down=lambda: vms.power(client, vm, "shutdown"),
        start=lambda: vms.power(client, vm, "start"),
        macs=[n.mac for n in hardware.nics],
        # Each reading takes a copy of the whole disk there.
        passes=1,
        release=disks.release,
    )
    return disks.feed
