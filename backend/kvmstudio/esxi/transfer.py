"""Copies of a VM from and to an ESXi server (see services.copies).

The server hands out the disks of a VM, and takes those of a new one, over
HTTPS under a lease: a permission that lasts as long as it is renewed. A lease
to import that ends before it is complete removes the VM it was making.
"""

from __future__ import annotations

import contextlib
import hashlib
import re
import shutil
import tempfile
import threading
import time
import uuid
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path
from types import TracebackType
from typing import Any

from ..backend import Backend
from ..backend.types import ForeignDisk
from ..config import Config
from ..errors import ApiException
from ..pve.vms import RemoteVm
from ..services import unfinished
from ..services.copies import (
    NO_FIRMWARE,
    NO_TPM,
    Source,
    SourceDisk,
    Tell,
    Written,
    powered_off,
    with_disks,
    working_space,
)
from ..services.tasks import Task
from ..services.unfinished import Sent
from . import devices, host, vms
from .client import FOLDER, HOST, POOL, EsxiClient, Ref, el, number, ref, text

# The server ends a lease it has not heard of for five minutes.
RENEW_S = 60.0
_POLL = 0.25
_UNIT = re.compile(r":(\d+)$")
# ESXi needs a key provider to give a VM a TPM, so none is made there.
_NICS = {"vmxnet3": "vmxnet3", "e1000": "e1000", "e1000e": "e1000e"}


class Lease:
    """The disks of a VM to read or to write, while this is entered."""

    def __init__(self, client: EsxiClient, method: str, target: Ref, *args: ET.Element) -> None:
        self._client = client
        answer = client.call(method, target, *args)
        self._ref: Ref = ("HttpNfcLease", text(answer, "returnval"))
        self._over = threading.Event()
        self.percent = 0
        # Key of each disk -> where it is read or written.
        self.disks: dict[str, str] = {}
        self.vmid = 0

    def __enter__(self) -> Lease:
        try:
            info = self._ready()
        except BaseException:
            self._give_up()
            raise
        for row in info.iterfind("deviceUrl"):
            if text(row, "disk") == "true":
                # The server names itself "*": it is the one we talk to.
                path = "/" + text(row, "url").split("/", 3)[-1]
                self.disks[text(row, "importKey") or text(row, "key")] = path
                self.disks[text(row, "key")] = path
        self.vmid = int(text(info, "entity") or 0)
        threading.Thread(target=self._renew, name="esxi-lease", daemon=True).start()
        return self

    def _ready(self) -> ET.Element:
        while True:
            state = text(self._read("state"), ".") or ""
            if state == "ready":
                return self._read("info")
            if state != "initializing":
                error = self._client.get(self._ref, "error").get("error")
                raise ApiException(409, "pve.task_failed", text(error, "localizedMessage") or state)
            time.sleep(_POLL)

    def _read(self, path: str) -> ET.Element:
        return self._client.value(self._ref, path)

    def _renew(self) -> None:
        while not self._over.wait(RENEW_S):
            with contextlib.suppress(ApiException):
                self._client.call("HttpNfcLeaseProgress", self._ref, el("percent", self.percent))

    def sums(self) -> dict[str, str]:
        """SHA-1 of the disks that went through, by key, from the servers that work it out."""
        with contextlib.suppress(ApiException):
            answer = self._client.call("HttpNfcLeaseGetManifest", self._ref)
            return {
                text(row, "key"): text(row, "sha1").lower()
                for row in answer.iterfind("returnval")
                if text(row, "sha1")
            }
        return {}

    def _give_up(self) -> None:
        with contextlib.suppress(ApiException):
            self._client.call("HttpNfcLeaseAbort", self._ref)

    def __exit__(
        self,
        kind: type[BaseException] | None,
        _value: BaseException | None,
        _trace: TracebackType | None,
    ) -> None:
        self._over.set()
        if kind is None:
            self._client.call("HttpNfcLeaseComplete", self._ref)
        else:
            self._give_up()


def _check_sum(name: str, expected: str | None, found: str) -> None:
    if expected is not None and expected != found:
        raise ApiException(409, "esxi.damaged", f"{name}: {expected} expected, {found} found")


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


def source(client: EsxiClient, backend: Backend, vmid: int) -> Source:
    """A VM of the server."""
    vm = vms.find(client, vmid)
    powered_off(vm.state)
    found = client.get(vms.vm_ref(vm), "config", "summary.storage")
    config = found.get("config")
    if config is None:
        raise ApiException(409, "esxi.unreadable", f"{vm.name}: no configuration")
    hardware, used = devices.get(client, vm), number(found.get("summary.storage"), "committed")
    disks = [
        # A system that runs there may lack the drivers of our own buses.
        SourceDisk("sata", size, _fetch(client, backend, vm, key, size))
        for key, size in devices.exported_disks(config)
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
    )


def _fetch(
    client: EsxiClient, backend: Backend, vm: RemoteVm, key: str, size: int
) -> Callable[[Task, Path, Written, Tell], None]:
    def write(task: Task, dest: Path, written: Written, tell: Tell) -> None:
        file = dest if written == "vmdk" else dest.with_suffix(".part.vmdk")
        share = 1.0 if written == "vmdk" else 0.6
        digest, done = hashlib.sha1(usedforsecurity=False), 0

        def on_read(chunk: bytes) -> None:
            nonlocal done
            digest.update(chunk)
            done += len(chunk)
            # Compressed on the way: its size is not known before the end.
            task.measure("receiving", done)
            tell(share * min(1.0, done / size))

        try:
            with Lease(client, "ExportVm", vms.vm_ref(vm)) as lease:
                full = f"/{vm.vmid}/{key}"
                path = lease.disks.get(full)
                if path is None:
                    raise ApiException(409, "pve.unsupported_disk", f"{key} cannot be exported")
                client.fetch(path, file, on_read)
                _check_sum(key, lease.sums().get(full), digest.hexdigest())
            if written != "vmdk":

                def step(part: float) -> None:
                    task.measure("converting", int(part * size), size)
                    tell(share + (1 - share) * part)

                disk = ForeignDisk(file.name, file, "vmdk", file.stat().st_size, size)
                backend.storage.convert_foreign(disk, dest, step)
        finally:
            if file != dest:
                file.unlink(missing_ok=True)

    return write


def _spec(
    source: Source, name: str, storage: str, network: str | None, identifier: str
) -> ET.Element:
    plan = devices.Plan([])
    for disk in source.disks:
        # SATA: read by every system without a driver to add.
        plan.add_disk("sata", storage, size=disk.size)
    linux = source.ostype in ("l24", "l26")
    for model in source.nics if network else []:
        plan.add_nic(_NICS.get(model, "vmxnet3" if linux else "e1000e"), network or "")
    config = el(
        "configSpec",
        el("name", name),
        el("instanceUuid", identifier),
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
    return el("spec", config, kind="VirtualMachineImportSpec")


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
    _room(client, storage, source.used)
    identifier = str(uuid.uuid4())
    spec = _spec(source, name, storage, network, identifier)
    space = working_space(config, source)
    source.unlock()

    def job(task: Task) -> dict[str, Any]:
        told = [NO_TPM] if source.tpm else []
        if source.uefi:
            told.append(NO_FIRMWARE)
        work = Path(tempfile.mkdtemp(prefix=".transfer-", dir=space))
        task.leftovers.add_folder(work)
        task.source, task.destination = source.host, client.host
        # Were this cut, the server would keep the VM half made.
        half_made = Sent(client.host, client.port, "", f"vm:{identifier}")
        task.leftovers.add_sent(half_made)
        try:
            with Lease(
                client, "ImportVApp", POOL, spec, ref("folder", FOLDER), ref("host", HOST)
            ) as lease:
                places = {
                    int(unit[1]): (key, path)
                    for key, path in lease.disks.items()
                    if (unit := _UNIT.search(key))
                }
                share = 0.96 / len(source.disks)
                for i, disk in enumerate(source.disks):
                    image = work / f"{i}.vmdk"

                    def converted(part: float, i: int = i) -> None:
                        task.report(share * (i + 0.4 * part), name)

                    converted(0)
                    disk.write(task, image, "vmdk", converted)
                    _room(client, storage, image.stat().st_size)
                    _send(task, lease, image, *places[i], share * i, share)
                    image.unlink()
                task.enter("creating")
                vmid = lease.vmid
                task.leftovers.removed(half_made.volume)
        except ApiException as exc:
            if exc.code != "pve.unreachable":
                task.leftovers.removed(half_made.volume)  # the lease took it away
            raise
        except BaseException:
            task.leftovers.removed(half_made.volume)
            raise
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return {"vmid": vmid, "name": name, "warnings": told}

    def _send(
        task: Task, lease: Lease, image: Path, key: str, path: str, at: float, share: float
    ) -> None:
        total, done = image.stat().st_size, 0
        digest = hashlib.sha1(usedforsecurity=False)

        def on_sent(chunk: bytes) -> None:
            nonlocal done
            digest.update(chunk)
            done += len(chunk)
            task.measure("sending", done, total)
            task.report(at + share * (0.4 + 0.6 * done / total), name)
            lease.percent = int(100 * task.progress)

        client.send("POST", path, image, on_sent, "application/x-vnd.vmware-streamVmdk")
        _check_sum(image.name, lease.sums().get(key), digest.hexdigest())

    return job


def clean(client: EsxiClient) -> list[str]:
    """Remove the VMs that copies cut on the way left half made on the server."""

    def delete(_node: str, volume: str) -> None:
        identifier = volume.removeprefix("vm:")
        found = client.read(HOST, "config.instanceUuid", through="vm", of="VirtualMachine")
        for vm in vms.list_vms(client):
            given = found.get(str(vm.vmid), {}).get("config.instanceUuid")
            if given is not None and given.text == identifier and vm.state == "shutoff":
                try:
                    vms.delete(client, vm)
                except ApiException as exc:
                    raise OSError(exc.detail) from exc  # kept for the next connection

    return unfinished.clean_there(client.host, client.port, delete)


def _room(client: EsxiClient, storage: str, needed: int) -> None:
    free = next((s.free for s in host.resources(client).storages if s.name == storage), None)
    if free is None:
        raise ApiException(404, "esxi.no_datastore", f"no datastore {storage}")
    if needed > free:
        detail = f"{needed} bytes to copy, {free} bytes free on {storage}"
        raise ApiException(409, "pve.no_space_there", detail)
