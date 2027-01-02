"""Copies of a VM from and to an ESXi server (see services.copies).

The server hands out the disks of a VM over HTTPS under a lease: a permission
that lasts as long as it is renewed. It could take those of a new VM the same
way, but would then keep nothing of a disk that is cut. So each disk is put in a
folder of the datastore in pieces of 2 GB, which the server puts together.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
import uuid
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Any
from urllib.parse import quote

from ..backend import Backend
from ..backend.types import ForeignDisk
from ..config import Config
from ..errors import ApiException
from ..private_files import sync_file
from ..pve import ssh
from ..pve.vms import RemoteVm
from ..services import follow, unfinished
from ..services.copies import (
    NO_FIRMWARE,
    NO_TEMPLATE,
    NO_TPM,
    Source,
    SourceDisk,
    Tell,
    Written,
    powered_off,
    taken_up,
    with_disks,
    work_folder,
    working_space,
)
from ..services.patience import Patience
from ..services.tasks import Task
from ..services.unfinished import Leftovers, Sent
from . import devices, files, host, layers, ssh_disk, vms
from .client import FOLDER, HOST, EsxiClient, Ref, el, file_path, number, text
from .stream import unpack

# The server ends a lease it has not heard of for five minutes.
RENEW_S = 60.0
# How often what is read of a disk is written down, for a copy that is cut.
NOTED = 256 * 1024 * 1024
_POLL = 0.25
SNAPSHOTS_NOT_THERE = "snapshots_not_there"
# ESXi needs a key provider to give a VM a TPM, so none is made there.
_NICS = {"vmxnet3": "vmxnet3", "e1000": "e1000", "e1000e": "e1000e"}


class Lease:
    """The disks of a VM to read, while this is entered."""

    def __init__(self, client: EsxiClient, vm: Ref) -> None:
        self._client = client
        self._ref: Ref = ("HttpNfcLease", text(client.call("ExportVm", vm), "returnval"))
        self._over = threading.Event()
        # Key of each disk -> where it is read.
        self.disks: dict[str, str] = {}

    def __enter__(self) -> Lease:
        try:
            info = self._ready()
        except BaseException:
            self._end("HttpNfcLeaseAbort")
            raise
        for row in info.iterfind("deviceUrl"):
            if text(row, "disk") == "true":
                # The server names itself "*": it is the one we talk to.
                path = text(row, "url").split("/", 3)[-1]
                self.disks[_device(row)] = self._where(row, path)
        threading.Thread(target=self._renew, name="esxi-lease", daemon=True).start()
        return self

    def _where(self, row: ET.Element, path: str) -> str:
        path = "/" + quote(path, safe="/%?&=:")
        host = text(row, "url").split("/", 3)[2]
        if not self._client.vcenter or host == "*":
            return path
        # Read from the host that has it.
        address = host if ":" in host else f"{host}:443"
        self._client.trust(address, text(row, "sslThumbprint"))
        return f"https://{address}{path}"

    def _ready(self) -> ET.Element:
        while True:
            state = text(self._client.value(self._ref, "state"), ".")
            if state == "ready":
                return self._client.value(self._ref, "info")
            if state != "initializing":
                error = self._client.get(self._ref, "error").get("error")
                raise ApiException(409, "pve.task_failed", text(error, "localizedMessage") or state)
            time.sleep(_POLL)

    def _renew(self) -> None:
        while not self._over.wait(RENEW_S):
            with contextlib.suppress(ApiException):
                self._client.call("HttpNfcLeaseProgress", self._ref, el("percent", 0))

    def sums(self) -> dict[str, str]:
        """SHA-1 of the disks that went through, by key, from the servers that work it out."""
        with contextlib.suppress(ApiException):
            answer = self._client.call("HttpNfcLeaseGetManifest", self._ref)
            return {
                _device(row): text(row, "sha1").lower()
                for row in answer.iterfind("returnval")
                if text(row, "sha1")
            }
        return {}

    def _end(self, method: str) -> None:
        with contextlib.suppress(ApiException):
            self._client.call(method, self._ref)

    def __exit__(
        self,
        kind: type[BaseException] | None,
        _value: BaseException | None,
        _trace: TracebackType | None,
    ) -> None:
        self._over.set()
        self._end("HttpNfcLeaseComplete" if kind is None else "HttpNfcLeaseAbort")


def _device(row: ET.Element) -> str:
    """ "/42/VirtualAHCIController0:0"; a vCenter server says "/vm-42/"."""
    return re.sub(r"^/vm-", "/", text(row, "key"))


def _ostype(guest: str) -> str:
    """The Proxmox VE name of a guest system of ESXi."""
    guest = guest.lower()
    if guest.startswith("win"):
        for sign, name in (("windows11", "win11"), ("srv", "win11"), ("windows9", "win10"),
                           ("windows8", "win8"), ("windows7", "win7")):  # fmt: skip
            if sign in guest:
                return name
        return "win7"
    others = ("otherguest", "dos", "os2", "freebsd", "darwin", "solaris", "netware", "vmkernel")
    return "other" if guest.startswith(others) else "l26"


def source(
    client: EsxiClient,
    backend: Backend,
    vmid: int,
    *,
    live: bool = False,
    snapshots: bool = False,
) -> Source:
    """A VM of the server.

    live: it may be running, and moves then. snapshots: they go with it.
    """
    vm = vms.find(client, vmid)
    client = client.on(vm.node)
    if not (live and vm.state == "running"):
        powered_off(vm.state)
    if (live or snapshots) and not backend.capabilities.follow_disks:
        raise ApiException(409, "copy.not_here", "Not on this system")
    found = client.get(vms.vm_ref(vm), "config", "summary.storage")
    config = found.get("config")
    if config is None:
        raise ApiException(409, "esxi.unreadable", f"{vm.name}: no configuration")
    hardware, used = devices.get(client, vm), number(found.get("summary.storage"), "committed")
    disks = [
        # A system that runs there may lack the drivers of our own buses.
        SourceDisk("sata", d.size, _fetch(client, backend, vm, d))
        for d in devices.exported_disks(config)
    ]
    return Source(
        host=client.host,
        name=vm.name,
        ostype=_ostype(text(config, "guestId")),
        memory_mib=hardware.memory_mib,
        sockets=hardware.sockets,
        cores=hardware.cores,
        uefi=hardware.uefi,
        secure_boot=text(config, "bootOptions/efiSecureBootEnabled") == "true",
        tpm=hardware.tpm,
        notes=hardware.notes,
        nics=[_NICS.get(n.model, "e1000e") for n in hardware.nics],
        disks=with_disks(disks),
        template=vm.template,
        used=used,
        # Each disk is received whole before it is converted.
        passing=used,
        version=_version(client, vm),
        feed=layers.feed(client, backend, vm, hardware, used, live=live, snapshots=snapshots),
    )


def _version(client: EsxiClient, vm: RemoteVm) -> str:
    """Another value once the VM has run, or its disks changed."""
    return text(client.value(vms.vm_ref(vm), "config"), "changeVersion")


def _fetch(
    client: EsxiClient, backend: Backend, vm: RemoteVm, disk: devices.ExportedDisk
) -> Callable[[Task, Path, Written, Tell], None]:
    size = disk.size

    def write(task: Task, dest: Path, written: Written, tell: Tell) -> None:
        stream, whole = dest.with_suffix(".part.vmdk"), dest.with_suffix(".part.raw")
        patience, left, mark = Patience(task), task.leftovers, f"held {dest.name}"

        def clear() -> None:
            stream.unlink(missing_ok=True)
            whole.unlink(missing_ok=True)

        def export() -> None:
            digest, done = hashlib.sha1(usedforsecurity=False), 0
            with Lease(client, vms.vm_ref(vm)) as lease, stream.open("wb") as file:
                key = f"/{vm.vmid}/{disk.key}"
                path = lease.disks.get(key)
                if path is None:
                    raise ApiException(409, "pve.unsupported_disk", f"{key} cannot be exported")
                for part in client.fetch(path):
                    file.write(part)
                    digest.update(part)
                    done += len(part)
                    patience.went_on()
                    # Compressed on the way: its size is not known before the end.
                    task.measure("receiving", done)
                    tell(0.6 * min(1.0, done / size))
                expected = lease.sums().get(key, digest.hexdigest())
            if expected != digest.hexdigest():
                found = f"{expected} expected, {digest.hexdigest()} found"
                raise ApiException(409, "esxi.damaged", f"{key}: {found}")

        def read_on(data: str, held: int) -> None:
            """The rest, from the file of the disk, empty places included."""
            datastore, _, path = data.removeprefix("[").partition("] ")
            noted = held
            with whole.open("r+b") as file:
                file.seek(held)
                while held < size:
                    try:
                        for part in client.fetch(file_path(datastore, path), held):
                            if part.strip(b"\0"):
                                file.write(part)
                            else:
                                file.seek(len(part), 1)
                            held += len(part)
                            patience.went_on()
                            task.measure("receiving", held, size)
                            tell(0.6 * held / size)
                            if held - noted >= NOTED:
                                file.flush()
                                os.fsync(file.fileno())
                                noted = held
                                left.mark(**{mark: held})
                    except ApiException as exc:
                        patience.wait(exc)

        try:
            came = ForeignDisk(stream.name, stream, "vmdk", 0, size)
            # What a copy that was cut left here: a part of the stream, or of the disk.
            held = int(left.done.get(mark, 0)) if whole.exists() else 0
            cut = held > 0 or stream.exists()
            while True:
                if not cut:
                    try:
                        export()
                        break
                    except ApiException as exc:
                        patience.wait(exc)
                cut = False
                if not held and disk.data and stream.exists():
                    held = unpack(stream, whole, size)
                    with whole.open("rb+") as file:
                        os.fsync(file.fileno())
                # Empty places are not left out there: from the start again, it may be shorter.
                if disk.data and (not stream.exists() or size - held <= stream.stat().st_size):
                    left.mark(**{mark: held})
                    stream.unlink(missing_ok=True)
                    read_on(disk.data, held)
                    came = ForeignDisk(whole.name, whole, "raw", size, size)
                    break
                held = 0
                whole.unlink(missing_ok=True)

            def step(part: float) -> None:
                task.measure("converting", int(part * size), size)
                tell(0.6 + 0.4 * part)

            dest.unlink(missing_ok=True)
            backend.storage.convert_foreign(came, dest, step, written)
        except BaseException as exc:
            if not task.goes_on(exc):
                clear()
            raise
        clear()

    return write


def _config(source: Source, name: str, storage: str, network: str | None, id_: str) -> ET.Element:
    """The VM without its disks."""
    plan = devices.Plan([])
    linux = source.ostype in ("l24", "l26")
    for model in source.nics if network else []:
        plan.add_nic(_NICS.get(model, "vmxnet3" if linux else "e1000e"), network or "")
    return el(
        "config",
        el("name", name),
        el("instanceUuid", id_),
        el("guestId", vms.GUESTS.get(source.ostype, vms.GUESTS["other"])),
        el("annotation", source.notes) if source.notes else None,
        el("files", el("vmPathName", f"[{storage}]")),
        el("numCPUs", source.sockets * source.cores),
        el("numCoresPerSocket", source.cores),
        el("memoryMB", (source.memory_mib + 3) // 4 * 4),
        *plan.changes,
        el("bootOptions", el("efiSecureBootEnabled", True))
        if source.uefi and source.secure_boot
        else None,
        el("firmware", "efi" if source.uefi else "bios"),
    )


def _send(
    client: EsxiClient, task: Task, image: Path, storage: str, folder: str, tell: Tell
) -> str:
    """Sends a disk; where it is there.

    One that was cut is sent again from its start, the server adds nothing to a
    file, and under another name: it keeps the first one locked for a while.
    """
    size, patience = image.stat().st_size, Patience(task)
    while True:
        done = 0

        def on_sent(count: int) -> None:
            nonlocal done
            done += count
            patience.went_on()
            task.measure("sending", done, size)
            tell(done / size)

        name = f"{image.stem}-{secrets.token_hex(3)}.vmdk"
        try:
            client.put(storage, f"{folder}/{name}", image, on_sent)
            return f"[{storage}] {folder}/{name}"
        except ApiException as exc:
            patience.wait(exc)


def to_server(
    source: Source,
    client: EsxiClient,
    config: Config,
    *,
    storage: str,
    network: str | None,
    name: str,
) -> Callable[[Task], dict[str, Any]]:
    """Check a copy to the server; the job makes it. Its disks go through this computer."""
    vms.check_name(name)
    devices.check_datastore(storage)
    if any(vm.name == name for vm in vms.list_vms(client)):
        raise ApiException(409, "vm.exists", f"{name} already exists on {client.host}")
    host.check_room(client, storage, source.used)
    if source.feed is not None and source.feed.states:
        source.feed.states, source.feed.left = [], 0
        left_there = [SNAPSHOTS_NOT_THERE]
    else:
        left_there = []
    if source.template and not client.vcenter:
        left_there.append(NO_TEMPLATE)
    identifier = str(uuid.uuid4())
    wanted = _config(source, name, storage, network, identifier)
    if source.followed:
        if client.vcenter:
            # Written over SSH, with an account of the host.
            source.unlock()
            raise ApiException(409, "esxi.live_through_vcenter", name)
        source.unlock()
        half_made = Sent(client.host, client.port, "", f"vm:{identifier}")
        space = work_folder(config)
        return _moved(source, client, wanted, half_made, storage, name, space, left_there)
    space = working_space(config, source)
    source.unlock()

    def job(task: Task) -> dict[str, Any]:
        told = [NO_TPM, *left_there] if source.tpm else list(left_there)
        if source.uefi:
            told.append(NO_FIRMWARE)
        left = task.leftovers
        task.source, task.destination = source.host, client.host
        half_made = Sent(client.host, client.port, "", f"vm:{identifier}")
        work = Path(left.done.get("work", ""))
        if not taken_up(task, source, work):
            for sent in list(left.sent):
                _remove(client, sent, task)
            work = Path(tempfile.mkdtemp(prefix=".transfer-", dir=space))
            left.add_folder(work)
            folder = f"kvmstudio-{secrets.token_hex(6)}"
            left.add_sent(Sent(client.host, client.port, "", f"dir:[{storage}] {folder}"))
            left.mark(version=source.version, work=str(work), folder=folder, written=0, disks=[])
        folder = left.done["folder"]
        waiting = next(s for s in left.sent if s.volume == f"dir:[{storage}] {folder}")

        def clear() -> None:
            _remove(client, waiting, task)
            shutil.rmtree(work, ignore_errors=True)

        try:
            if "made" not in left.done:
                files.make_folder(client, f"[{storage}] {folder}")
                left.mark(made=True)
            share = 0.96 / len(source.disks)
            for i, disk in enumerate(source.disks):
                if i < len(left.done["disks"]):
                    continue

                def tell(part: float, i: int = i) -> None:
                    task.report(share * (i + part), name)

                tell(0)
                image = work / f"{i}.vmdk"
                if i >= left.done["written"]:
                    disk.write(task, image, "vmdk", lambda p, tell=tell: tell(0.3 * p))  # type: ignore[misc]
                    # What is sent, then the disk the server makes of it.
                    host.check_room(client, storage, 2 * image.stat().st_size)
                    sync_file(image)
                    left.mark(written=i + 1)
                if not left.done.get("sent"):
                    sent_disk = _send(
                        client, task, image, storage, folder,
                        lambda p, tell=tell: tell(0.3 + 0.5 * p),  # type: ignore[misc]
                    )  # fmt: skip
                    left.mark(sent=sent_disk)
                sent_disk = left.done["sent"]
                task.enter("creating")
                # A name of its own: the server may still be making the one of a cut copy.
                made_disk = f"[{storage}] {folder}/{secrets.token_hex(3)}-{i}.vmdk"
                files.copy_disk(
                    client, sent_disk, made_disk,
                    lambda p, tell=tell: tell(0.8 + 0.2 * p),  # type: ignore[misc]
                )  # fmt: skip
                left.mark(disks=[*left.done["disks"], made_disk], sent="")
                files.delete(client, sent_disk)
                image.unlink()
            left.last_step()
            left.add_sent(half_made)
            made = client.run("CreateVM_Task", FOLDER, wanted, *client.beside())
            vmid = int(made.text or 0) if made is not None else 0
            vm = vms.find(client, vmid)
            home = text(client.value(vms.vm_ref(vm), "config.files"), "vmPathName").rpartition("/")
            plan = devices.Plan([])
            for i, disk_file in enumerate(left.done["disks"]):
                # SATA: read by every system without a driver to add.
                plan.attach_disk("sata", f"{home[0]}/disk-{i}.vmdk")
                files.move_disk(client, disk_file, f"{home[0]}/disk-{i}.vmdk")
            client.run("ReconfigVM_Task", vms.vm_ref(vm), el("spec", *plan.changes))
            if source.template and client.vcenter:
                client.call("MarkAsTemplate", vms.vm_ref(vm))
            task.leftovers.removed(half_made.volume)
        except BaseException as exc:
            if not task.goes_on(exc):
                _remove(client, half_made, task)
                clear()
            raise
        clear()
        return {"vmid": vmid, "name": name, "warnings": told}

    return job


def _moved(
    source: Source,
    client: EsxiClient,
    wanted: ET.Element,
    half_made: Sent,
    storage: str,
    name: str,
    space: Path,
    told: list[str],
) -> Callable[[Task], dict[str, Any]]:
    """The VM is made with empty disks, then what they hold is written over SSH."""
    feed = source.feed
    assert feed is not None  # noqa: S101 - what makes it followed

    def job(task: Task) -> dict[str, Any]:
        warnings = [
            *told,
            *([NO_TPM] if source.tpm else []),
            *([NO_FIRMWARE] if source.uefi else []),
        ]
        task.source, task.destination = source.host, client.host
        task.enter("creating")
        left = task.leftovers
        for sent in list(left.sent):
            _remove(client, sent, task)
        left.from_the_start()
        try:
            with (
                ssh_disk.turned_on(client, left),
                tempfile.TemporaryDirectory(prefix=".transfer-", dir=space) as work,
            ):
                left.add_folder(Path(work))
                left.add_sent(half_made)
                made = client.run("CreateVM_Task", FOLDER, wanted, *client.beside())
                vm = vms.find(client, int(made.text or 0) if made is not None else 0)
                plan = devices.Plan([])
                for disk in source.disks:
                    plan.new_disk("sata", storage, -(-disk.size // 1024**2) * 1024)
                note = el("annotation", follow.UNFINISHED)
                client.run("ReconfigVM_Task", vms.vm_ref(vm), el("spec", note, *plan.changes))
                config = client.value(vms.vm_ref(vm), "config")
                key = ssh_disk.host_key(client)
                with ssh.login(client.host, key, client.secret, client.username) as (_, start):
                    places = [d.data or "" for d in devices.exported_disks(config)]
                    there = _There(client, vm, start, places, source.notes, left, half_made)
                    warnings += follow.follow(
                        task, name, feed, len(source.disks), there, Path(work)
                    )
        except BaseException:
            _remove(client, half_made, task)
            raise
        return {"vmid": vm.vmid, "name": name, "warnings": warnings}

    return job


@dataclass(frozen=True, slots=True)
class _There:
    """A new VM of the server, for its disks to be written."""

    client: EsxiClient
    vm: RemoteVm
    ssh: ssh.Start
    places: list[str]
    notes: str
    left: Leftovers
    half_made: Sent

    @contextlib.contextmanager
    def write(self, disk: int) -> Iterator[follow.Writer]:
        yield lambda: ssh_disk.opened(self.client, self.ssh, self.places[disk])

    def snapshot(self, state: follow.State, task: Task) -> None:
        # Nothing but the server itself writes what comes after a snapshot.
        raise ApiException(409, "copy.not_here", "no snapshot can be brought to this server")

    def finish(self) -> None:
        note = el("annotation", self.notes)
        self.client.run("ReconfigVM_Task", vms.vm_ref(self.vm), el("spec", note))
        self.left.last_step()
        self.left.removed(self.half_made.volume)

    def start(self) -> None:
        vms.power(self.client, self.vm, "start")


def _remove(client: EsxiClient, left: Sent, task: Task) -> None:
    """Now, or at the next connection if the server no longer answers."""
    if left in task.leftovers.sent:
        with contextlib.suppress(ApiException, OSError):
            _delete(client, left.volume)
            task.leftovers.removed(left.volume)


def _delete(client: EsxiClient, volume: str) -> None:
    kind, _, what = volume.partition(":")
    if kind == "dir":
        files.delete(client, what)
        return
    if kind == "service":
        ssh_disk.turn_off(client)
        return
    if kind == "snapshot":
        vmid, _, name = what.partition(":")
        vm = next((vm for vm in vms.list_vms(client) if vm.vmid == int(vmid)), None)
        if vm is not None and any(s.name == name for s in vms.snapshots(client, vm)):
            vms.on_snapshot(client, vm, name, "delete")
        return
    for place in client.places():
        found = place.read(HOST, "config.instanceUuid", through="vm", of="VirtualMachine")
        for vm in vms.list_vms(client):
            given = found.get(str(vm.vmid), {}).get("config.instanceUuid")
            if given is not None and given.text == what and vm.state == "shutoff":
                vms.delete(client, vm)


def clean(client: EsxiClient) -> list[str]:
    """Remove what copies that were cut left on the server."""

    def delete(_node: str, volume: str) -> None:
        try:
            _delete(client, volume)
        except ApiException as exc:
            raise OSError(exc.detail) from exc  # kept for the next connection

    return unfinished.clean_there(client.host, client.port, delete)
