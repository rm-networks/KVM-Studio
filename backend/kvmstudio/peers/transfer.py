"""Copies of a VM from and to another KVM Studio (see services.copies, services.handover)."""

from __future__ import annotations

import contextlib
import hashlib
import http.client
import json
import shutil
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from ..backend import Backend
from ..backend.profiles import DiskBus
from ..backend.types import ForeignDisk
from ..config import Config
from ..errors import ApiException
from ..services.copies import (
    NO_FIRMWARE,
    NO_TPM,
    Source,
    SourceDisk,
    Tell,
    Written,
    with_disks,
    working_space,
)
from ..services.tasks import Task
from .peers import PeerClient

BLOCK = 1024 * 1024
# A piece sent at once: under what the other side takes in one request.
PIECE = 4 * 1024 * 1024
# A connection that breaks is tried again for this long, as long as nothing comes.
PATIENCE_S = 90.0
RETRY_S = 2.0
POLL_S = 0.5

Job = Callable[[Task], dict[str, Any]]


def _ask(client: PeerClient, method: str, path: str, body: Any = None) -> Any:
    """The answer of the peer, whose refusals come back as they are."""
    data = json.dumps(body).encode() if body is not None else None
    status, answer = client.request(method, f"/api{path}", data)
    try:
        read = json.loads(answer) if answer else None
    except ValueError as exc:
        raise ApiException(502, "peer.not_kvm_studio", f"{client.address}: {exc}") from exc
    if status < 300:
        return read
    error = read.get("error") if isinstance(read, dict) else None
    if not isinstance(error, dict):
        if status in (404, 405):  # it does not know what we ask
            raise ApiException(409, "peer.too_old", client.address)
        raise ApiException(502, "peer.not_kvm_studio", f"{client.address}: HTTP {status}")
    raise ApiException(
        status if status != 401 else 409, str(error.get("code")), str(error.get("detail"))
    )


class _Patience:
    """How long to insist on a connection that breaks: from the last thing that went through."""

    def __init__(self, task: Task) -> None:
        self._task = task
        self._since = time.monotonic()

    def went_on(self) -> None:
        self._since = time.monotonic()

    def wait(self, exc: Exception) -> None:
        if time.monotonic() - self._since > PATIENCE_S:
            raise exc
        self._task.cancel.wait(RETRY_S)
        self._task.report(self._task.progress)  # ends here when it was cancelled


def _follow(client: PeerClient, task: Task, there: dict[str, Any], tell: Tell) -> dict[str, Any]:
    """Waits for a task of the peer, telling how far it is as if it were ours."""
    path, patience = f"/tasks/{there['id']}", _Patience(task)
    try:
        while there["state"] == "running":
            time.sleep(POLL_S)
            try:
                there = _ask(client, "GET", path)
                patience.went_on()
            except ApiException as exc:
                if exc.code != "pve.unreachable":
                    raise
                patience.wait(exc)
                continue
            if there.get("total_bytes"):
                task.measure(
                    cast(Any, there["phase"]), int(there["done_bytes"]), int(there["total_bytes"])
                )
            tell(float(there["progress"]))
    except BaseException:
        with contextlib.suppress(ApiException):
            _ask(client, "POST", f"{path}/cancel")
        raise
    if there["state"] != "done":
        code = str(there.get("error_code") or "task.failed")
        raise ApiException(409, code, str(there.get("error_detail") or client.address))
    return dict(there["result"])


def _fetch(client: PeerClient, task: Task, path: str, dest: Path, size: int, tell: Tell) -> str:
    """Reads a file of the peer, going on where it was when the connection breaks; its digest."""
    digest, held, patience = hashlib.sha256(), 0, _Patience(task)
    with dest.open("wb") as file:
        while held < size:
            try:
                with client.stream("GET", f"/api{path}?offset={held}") as answer:
                    while block := answer.read(BLOCK):
                        file.write(block)
                        digest.update(block)
                        held += len(block)
                        patience.went_on()
                        task.measure("receiving", held, size)
                        tell(held / size)
                if held < size:
                    raise http.client.IncompleteRead(b"", size - held)
            except (OSError, http.client.HTTPException) as exc:
                patience.wait(ApiException(503, "pve.unreachable", f"{client.address}: {exc}"))
            except ApiException as exc:
                if exc.code != "pve.unreachable":
                    raise
                patience.wait(exc)
    return digest.hexdigest()


def from_peer(client: PeerClient, backend: Backend, uuid: str) -> tuple[Source, Callable[[], None]]:
    """A VM of the peer, and what to call once the copy is over."""
    given = _ask(client, "POST", "/handover/out", {"uuid": uuid})
    vm, base = given["vm"], f"/handover/out/{given['id']}"

    def close() -> None:
        with contextlib.suppress(ApiException):
            _ask(client, "DELETE", base)

    def fetch(number: int, capacity: int) -> Callable[[Task, Path, Written, Tell], None]:
        def write(task: Task, dest: Path, written: Written, tell: Tell) -> None:
            path = f"{base}/disks/{number}"
            made = _follow(client, task, _ask(client, "POST", path), lambda p: tell(0.3 * p))
            size = int(made["size"])
            free = shutil.disk_usage(dest.parent).free
            if free < 2 * size:  # what comes, then the disk made of it
                raise ApiException(409, "pve.no_space", f"{2 * size} bytes to copy, {free} free")
            with tempfile.TemporaryDirectory(prefix=".receiving-", dir=dest.parent) as space:
                came = Path(space) / "disk.qcow2"
                digest = _fetch(client, task, path, came, size, lambda p: tell(0.3 + 0.5 * p))
                if digest != made["sha256"]:
                    raise ApiException(409, "handover.damaged", f"disk {number}")
                task.enter("converting")
                # From another computer: checked before QEMU opens it.
                foreign = ForeignDisk(came.name, came, "qcow2", size, capacity)
                if written == "qcow2":
                    backend.storage.convert_foreign(foreign, dest, lambda p: tell(0.8 + 0.2 * p))
                    return
                plain = Path(space) / "plain.qcow2"
                backend.storage.convert_foreign(foreign, plain, lambda p: tell(0.8 + 0.1 * p))
                backend.storage.copy_with_progress(
                    plain, "qcow2", dest, written, lambda p: tell(0.9 + 0.1 * p)
                )

        return write

    def firmware(file: Path) -> bool:
        with client.stream("GET", f"/api{base}/firmware") as answer:
            data = answer.read(64 * 1024 * 1024)
        if data:
            file.write_bytes(data)
        return bool(data)

    try:
        source = Source(
            host=client.host,
            name=str(vm["name"]),
            ostype=str(vm["ostype"]),
            memory_mib=int(vm["memory_mib"]),
            sockets=1,
            cores=int(vm["vcpus"]),
            uefi=bool(vm["uefi"]),
            secure_boot=bool(vm["secure_boot"]),
            tpm=bool(vm["tpm"]),
            notes=str(vm["notes"]),
            nics=[str(n) for n in vm["nics"]],
            disks=with_disks(
                [
                    SourceDisk(cast(DiskBus, d["bus"]), int(d["size"]), fetch(i, int(d["size"])))
                    for i, d in enumerate(vm["disks"])
                ]
            ),
            firmware=firmware if vm["uefi"] else None,
        )
    except BaseException as exc:
        close()
        if isinstance(exc, (KeyError, TypeError, ValueError)):
            raise ApiException(502, "peer.not_kvm_studio", client.address) from exc
        raise
    return source, close


def closing(job: Job, close: Callable[[], None]) -> Job:
    def run(task: Task) -> dict[str, Any]:
        try:
            return job(task)
        finally:
            close()

    return run


def _send(client: PeerClient, task: Task, base: str, number: int, path: Path, tell: Tell) -> str:
    """Sends a disk in pieces, going on from what arrived when the connection breaks."""
    size, held, digest = path.stat().st_size, 0, hashlib.sha256()
    hashed, patience = 0, _Patience(task)
    with path.open("rb") as file:
        while held < size:
            file.seek(held)
            piece = file.read(PIECE)
            try:
                status, answer = client.request(
                    "PUT",
                    f"/api{base}/disks/{number}?offset={held}",
                    piece,
                    kind="application/octet-stream",
                )
            except ApiException as exc:
                if exc.code != "pve.unreachable":
                    raise
                patience.wait(exc)
                with contextlib.suppress(ApiException):  # it may have come, but not the answer
                    held = int(_ask(client, "GET", base)["held"][number])
                continue
            if status != 204:
                try:
                    error = json.loads(answer)["error"]
                    refusal = ApiException(409, str(error["code"]), str(error["detail"]))
                except (ValueError, KeyError, TypeError):
                    refusal = ApiException(
                        502, "peer.not_kvm_studio", f"{client.address}: HTTP {status}"
                    )
                raise refusal
            held += len(piece)
            patience.went_on()
            task.measure("sending", held, size)
            tell(held / size)
        file.seek(0)
        while block := file.read(BLOCK):
            digest.update(block)
            hashed += len(block)
    return digest.hexdigest()


def to_peer(
    source: Source,
    client: PeerClient,
    config: Config,
    *,
    name: str,
    folder: str,
    network: str | None,
) -> Job:
    """Check a copy to the peer; the job makes it."""
    space = working_space(config, source)
    source.unlock()
    vm = {
        "name": source.name,
        "ostype": source.ostype,
        "memory_mib": source.memory_mib,
        "vcpus": source.sockets * source.cores,
        "uefi": source.uefi,
        "secure_boot": source.secure_boot,
        "tpm": source.tpm,
        "notes": source.notes[:8192],
        "nics": source.nics,
        "disks": [{"bus": d.bus, "size": d.size} for d in source.disks],
    }
    asked = {"vm": vm, "name": name, "folder": folder, "network": network}
    base = f"/handover/in/{_ask(client, 'POST', '/handover/in', asked)['id']}"

    def job(task: Task) -> dict[str, Any]:
        task.source, task.destination = source.host, client.host
        finished = False
        try:
            with tempfile.TemporaryDirectory(prefix=".sending-", dir=space) as work:
                task.leftovers.add_folder(Path(work))
                total, done = sum(d.size for d in source.disks) or 1, 0
                digests = []
                for number, disk in enumerate(source.disks):
                    path = Path(work) / f"{number}.qcow2"

                    def tell(part: float, done: int = done, size: int = disk.size) -> None:
                        task.report(0.75 * (done + part * size) / total, name)

                    disk.write(task, path, "qcow2", lambda p, tell=tell: tell(0.3 * p))  # type: ignore[misc]
                    digests.append(
                        _send(client, task, base, number, path,
                              lambda p, tell=tell: tell(0.3 + 0.7 * p))  # type: ignore[misc]
                    )  # fmt: skip
                    path.unlink()
                    done += disk.size
                if source.uefi and source.firmware is not None:
                    dump = Path(work) / "firmware.raw"
                    if source.firmware(dump):
                        client.request("PUT", f"/api{base}/firmware", dump.read_bytes(),
                                       kind="application/octet-stream")  # fmt: skip
            there = _ask(client, "POST", f"{base}/finish", {"digests": digests})
            finished = True  # from here the peer cleans up by itself
            made = _follow(
                client, task, there, lambda p: task.report(0.75 + 0.25 * min(p, 0.99), name)
            )
        finally:
            if not finished:
                with contextlib.suppress(ApiException):
                    _ask(client, "DELETE", base)
        warnings = [w for w in made.get("warnings", []) if w in (NO_TPM, NO_FIRMWARE)]
        return {"uuid": made.get("uuid"), "name": name, "warnings": warnings}

    return job
