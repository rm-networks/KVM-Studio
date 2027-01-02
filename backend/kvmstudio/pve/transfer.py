"""Copies of a VM from and to a Proxmox VE server (see services.copies)."""

from __future__ import annotations

import contextlib
import secrets
import shutil
import tempfile
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote

from ..backend import Backend
from ..backend.errors import BackendError
from ..backend.profiles import DiskBus
from ..config import Config
from ..errors import ApiException
from ..private_files import sync_file
from ..services import follow, unfinished
from ..services.copies import (
    NO_FIRMWARE,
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
from ..services.patience import RESTART_S, RETRY_S, Patience
from ..services.tasks import Task
from ..services.unfinished import Leftovers, Sent
from . import snapshots as snaps
from . import ssh
from . import vms as remote
from .client import TASK_SILENCE_S, PveClient
from .servers import Server, Servers
from .upload import Content, check_room, checksum, send_file, stored_name

# Highest number of disks Proxmox VE takes on each bus.
_SLOTS: dict[remote.Bus, int] = {"scsi": 31, "virtio": 16, "sata": 6, "ide": 4}


@dataclass(frozen=True, slots=True)
class _Volume:
    disk: remote.RemoteDisk
    format: str
    size: int


def _address(client: PveClient, node: str) -> str:
    """Where a node of the cluster answers; a server alone is the one we talk to."""
    rows = client.get("/cluster/status") or []
    members = [r for r in rows if r.get("type") == "node"]
    for row in members:
        if row.get("name") == node and len(members) > 1 and not row.get("local"):
            return str(row["ip"])
    return client.host


def _volume(client: PveClient, vm: remote.RemoteVm, volid: str) -> dict[str, Any]:
    storage = remote.check_id(volid.partition(":")[0])
    rows = client.get(f"/nodes/{vm.node}/storage/{storage}/content", vmid=vm.vmid) or []
    for row in rows:
        if row.get("volid") == volid:
            return dict(row)
    raise ApiException(409, "pve.unsupported_disk", f"{volid} cannot be read")


# volume, its format, the file to write and its format, how far it is; then what
# a copy that was cut left in the file, and who hears how much is safely there.
_Read = Callable[[str, str, Path, str, Tell, int, Callable[[int], None]], None]


def _ssh_key(servers: Servers, server: Server, address: str, accepted_key: str | None) -> str:
    """The key of the server, once the person has accepted it."""
    key = server.ssh_keys.get(address)
    shown = ssh.host_key(address)
    if shown != key:
        print_ = ssh.key_fingerprint(shown)
        if accepted_key != print_:
            code = "pve.ssh_changed" if key else "pve.ssh_unknown"
            # Which server: a copy between two of them asks for each in turn.
            raise ApiException(409, code, f"{print_} {address}")
        servers.accept_ssh_key(server.id, address, shown)
    return shown


def _reader(
    servers: Servers,
    server: Server,
    backend: Backend,
    client: PveClient,
    node: str,
    accepted_key: str | None,
) -> _Read:
    """Reads volumes over SSH, once the key of the server is accepted."""
    if not backend.capabilities.remote_disk_copy:
        raise ApiException(409, "pve.no_copy_here", "Disks cannot be copied to this computer")
    address = _address(client, node)
    key = _ssh_key(servers, server, address, accepted_key)

    def copy(
        volume: str,
        fmt: str,
        dest: Path,
        dest_fmt: str,
        tell: Tell,
        held: int,
        on_held: Callable[[int], None],
    ) -> None:
        with ssh.remote_volume(address, key, client.secret, volume, fmt) as served:
            backend.storage.copy_served(served, dest, dest_fmt, tell, held, on_held)

    return copy


# Sends a file to a storage of a node, telling how far it is; the volume it became.
# Then whether it goes there directly.
_Send = tuple[Callable[[Task, str, Path, Tell], str], bool]


def sender(
    servers: Servers,
    server: Server,
    backend: Backend,
    client: PveClient,
    node: str,
    accepted_key: str | None,
    content: Content = "import",
) -> _Send:
    """Over SSH when root can: a broken connection is then taken up where it was."""

    def through_the_api(task: Task, storage: str, file: Path, tell: Tell) -> str:
        return send_file(client, task, node, storage, content, file, tell)

    if (
        client.is_token
        or client.username != "root@pam"
        or not backend.capabilities.remote_disk_copy
        or not ssh.SENDS
    ):
        return through_the_api, False
    address = _address(client, node)
    try:
        key = _ssh_key(servers, server, address, accepted_key)
    except ApiException as exc:
        if exc.code in ("pve.no_ssh", "pve.ssh_unreachable"):
            return through_the_api, False
        raise

    def over_ssh(task: Task, storage: str, file: Path, tell: Tell) -> str:
        volume, size, patience = (
            f"{storage}:{content}/{stored_name(file.name)}",
            file.stat().st_size,
            Patience(task),
        )
        login, last = (address, key, client.secret), -1

        def on_sent(held: int) -> None:
            nonlocal last
            if held > last:
                last = held
                patience.went_on()
            task.measure("sending", held, size)
            tell(held / size)

        expected = checksum(file, task)
        while True:
            try:
                if last < size:
                    ssh.send_file(*login, volume, file, on_sent)
                task.enter("checking")
                found = ssh.file_sum(*login, volume)
                break
            except ApiException as exc:
                patience.wait(exc)
        if found != expected:
            raise ApiException(409, "pve.damaged", f"{volume}: {expected} expected, {found} found")
        return volume

    return over_ssh, True


def source(
    servers: Servers,
    server: Server,
    backend: Backend,
    vmid: int,
    accepted_key: str | None,
    *,
    live: bool = False,
    snapshots: bool = False,
) -> Source:
    """A VM of the server, whose disks are read over SSH.

    live: it may be running, and moves then. snapshots: they go with it.
    """
    client = servers.client(server.id)
    if client.is_token or client.username != "root@pam":
        raise ApiException(403, "pve.root_only", "Reading a disk takes the root@pam account")
    vm = remote.find(client, vmid)
    if not (live and vm.state == "running"):
        powered_off(vm.state)
    if (live or snapshots) and not backend.capabilities.follow_disks:
        raise ApiException(409, "copy.not_here", "Not on this system")
    config = remote.config_of(client, vm)
    reader: list[_Read] = []

    def unlock() -> None:
        reader.append(_reader(servers, server, backend, client, vm.node, accepted_key))

    def fetch(volume: _Volume) -> Callable[[Task, Path, Written, Tell], None]:
        def write(task: Task, dest: Path, written: Written, tell: Tell) -> None:
            def step(part: float) -> None:
                task.measure("receiving", int(part * volume.size), volume.size)
                tell(part)

            step(0)
            held = f"held {dest.name}"
            reader[0](
                volume.disk.volume,
                volume.format,
                dest,
                written,
                step,
                int(task.leftovers.done.get(held, 0)),
                lambda count: task.leftovers.mark(**{held: count}),
            )

        return write

    def firmware(file: Path) -> bool:
        if config.efi_volume is None:
            return False
        try:
            row = _volume(client, vm, config.efi_volume)
            fmt = str(row.get("format", "raw"))
            reader[0](config.efi_volume, fmt, file, "raw", lambda _p: None, 0, lambda _n: None)
        except (ApiException, BackendError):
            return False
        return True

    volumes, used = [], 0
    for disk in config.disks:
        if ":" not in disk.volume:
            raise ApiException(409, "pve.unsupported_disk", f"{disk.volume} is a disk of the host")
        row = _volume(client, vm, disk.volume)
        volumes.append(_Volume(disk, str(row.get("format", "raw")), int(row.get("size") or 1)))
        used += int(row.get("used") or 0)  # only told for thin volumes
    return Source(
        host=server.host,
        name=vm.name,
        ostype=config.ostype,
        memory_mib=config.memory_mib,
        sockets=config.sockets,
        cores=config.cores,
        uefi=config.uefi,
        secure_boot=config.secure_boot,
        tpm=config.tpm,
        notes=config.notes,
        nics=[model for model, _bridge in config.nics],
        disks=with_disks([SourceDisk(v.disk.bus, v.size, fetch(v), v.disk.key) for v in volumes]),
        template=vm.template,
        used=used,
        firmware=firmware,
        unlock=unlock,
        version=_version(client, vm, volumes),
        feed=_feed(servers, server, client, vm, config, volumes, live=live, snapshots=snapshots),
    )


def _feed(
    servers: Servers,
    server: Server,
    client: PveClient,
    vm: remote.RemoteVm,
    config: remote.RemoteConfig,
    volumes: list[_Volume],
    *,
    live: bool,
    snapshots: bool,
) -> follow.Feed:
    found = snaps.all_of(client, vm) if snapshots else []
    states, left = follow.lineage(
        (
            (follow.State(s.name, s.name, s.description, s.memory or s.memory_left), s.parent)
            for s in found
        ),
        next((s.name for s in found if s.current), None),
    )

    def login() -> tuple[str, str, str]:
        address = _address(client, vm.node)
        return address, servers.server(server.id).ssh_keys[address], client.secret

    @contextlib.contextmanager
    def read(disk: int, snapshot: str, _task: Task) -> Iterator[list[follow.Layer]]:
        volume = volumes[disk]
        with ssh.remote_volume(
            *login(), volume.disk.volume, volume.format, snapshot=snapshot
        ) as served:
            yield [follow.Layer(follow.at(served.socket))]

    def digests(disk: int, snapshot: str) -> follow.Digests:
        volume = volumes[disk]
        return ssh.disk_digests(*login(), volume.disk.volume, volume.format, snapshot)

    return follow.Feed(
        states=states,
        left=left,
        running=live and vm.state == "running",
        read=read,
        state=lambda: remote.find(client, vm.vmid).state,
        shut_down=lambda: remote.power(client, vm, "shutdown"),
        start=lambda: remote.power(client, vm, "start"),
        digests=digests,
        macs=config.macs,
    )


# What the server does with a VM without touching its disks.
_HARMLESS = {
    "vncproxy",
    "vncshell",
    "termproxy",
    "vzdump",
    "qmclone",
    "qmsnapshot",
    "qmdelsnapshot",
}


def _version(client: PveClient, vm: remote.RemoteVm, volumes: list[_Volume]) -> str:
    """The disks of a VM and the last task that may have changed what they hold."""
    try:
        tasks = client.get(f"/nodes/{vm.node}/tasks", vmid=vm.vmid, source="all", limit=500) or []
    except ApiException:
        return ""
    last = next((str(t["upid"]) for t in tasks if t.get("type") not in _HARMLESS), "")
    return "\n".join([last, *(f"{v.disk.volume} {v.size}" for v in volumes)])


def import_storage(client: PveClient, node: str) -> remote.Storage:
    """The storage of the node that takes uploaded disks, the one with the most room."""
    found = [s for s in remote.storages(client, node) if "import" in s.content]
    if not found:
        raise ApiException(
            409, "pve.no_import_storage", f"No storage of {node} takes the content type Import"
        )
    return max(found, key=lambda s: s.free)


def _room(client: PveClient, node: str, storage: str, needed: int) -> None:
    """Before anything is copied; an account may not be told the room there is."""
    free = next((s.free for s in remote.storages(client, node) if s.name == storage), None)
    if free is not None and needed > free:
        raise ApiException(
            409, "pve.no_space_there", f"{needed} bytes to copy, {free} bytes free on {storage}"
        )


def _places(disks: list[SourceDisk]) -> list[str]:
    """Where each disk goes in the new VM: where it was, or the next place of its bus."""
    places: list[str] = []
    slots: dict[remote.Bus, int] = {}
    for disk in disks:
        if disk.key is not None:
            places.append(disk.key)
            continue
        bus = _bus_there(disk.bus)
        slot = slots.get(bus, 0)
        if slot >= _SLOTS[bus]:
            raise ApiException(409, "pve.too_many_disks", f"too many {bus} disks")
        slots[bus] = slot + 1
        places.append(f"{bus}{slot}")
    return places


def _form(
    source: Source, *, node: str, storage: str, bridge: str | None, name: str, places: list[str]
) -> dict[str, Any]:
    """The settings of the new VM, without its disks."""
    form = remote.definition(
        remote.NewRemoteVm(
            node=node,
            name=name,
            ostype=source.ostype,
            memory_mib=source.memory_mib,
            cores=source.cores,
            sockets=source.sockets,
            storage=storage,
            disk_gib=0,
            bus="scsi",
            bridge=None,
            nic_model="virtio",
            iso=None,
            uefi=source.uefi,
            secure_boot=source.secure_boot,
            tpm=source.tpm,
            start=False,
        )
    )
    if source.notes:
        form["description"] = source.notes
    # The one that moves keeps its addresses: the source is off then.
    macs = source.feed.macs if source.feed and source.feed.running else []
    if bridge:
        for i, model in enumerate(source.nics):
            mac = macs[i] if i < len(macs) else ""
            form[f"net{i}"] = f"{model}{f'={mac}' if mac else ''},bridge={bridge}"
    form["boot"] = f"order={places[0]}"
    return form


# Storages made of files, where only qcow2 keeps snapshots.
_OF_FILES = {"dir", "nfs", "cifs", "cephfs", "glusterfs", "btrfs"}


def _moved(
    source: Source,
    servers: Servers,
    server: Server,
    backend: Backend,
    accepted_key: str | None,
    *,
    node: str,
    storage: str,
    bridge: str | None,
    name: str,
    places: list[str],
    space: Path,
) -> Callable[[Task], dict[str, Any]]:
    """The VM is made with empty disks, then what they hold is brought (services.follow)."""
    client, feed = servers.client(server.id), source.feed
    if feed is None or client.is_token or client.username != "root@pam":
        raise ApiException(403, "pve.root_only", "Writing a disk takes the root@pam account")
    address = _address(client, node)
    key = _ssh_key(servers, server, address, accepted_key)
    kind = next(
        (str(r.get("type")) for r in remote.storage_rows(client, node) if r["storage"] == storage),
        "",
    )
    _room(client, node, storage, source.used)
    form = _form(source, node=node, storage=storage, bridge=bridge, name=name, places=places)
    fmt = "qcow2" if kind in _OF_FILES else "raw"
    for place, disk in zip(places, source.disks, strict=True):
        # In GiB, by whole KiB.
        form[place] = f"{storage}:{-(-disk.size // 1024) / 1024**2:.10f}" + (
            ",format=qcow2" if fmt == "qcow2" else ""
        )
    form["description"] = follow.UNFINISHED
    identifier = str(uuid.uuid4())
    form["smbios1"] = f"uuid={identifier}"
    half_made = Sent(client.host, client.port, node, f"vm:{identifier}")

    def job(task: Task) -> dict[str, Any]:
        told = [NO_TPM] if source.tpm else []
        task.source, task.destination = source.host, client.host
        task.enter("creating")
        left = task.leftovers
        _forget_sent(client, left)
        left.from_the_start()
        try:
            with tempfile.TemporaryDirectory(prefix=".transfer-", dir=space) as work:
                left.add_folder(Path(work))
                left.add_sent(half_made)
                variables = Path(work) / f"kvmstudio-{secrets.token_hex(6)}-efi.raw"
                given = source.uefi and source.firmware and source.firmware(variables)
                vm = remote.find(client, _create_there(client, node, form))
                config = remote.config_of(client, vm)
                if given and config.efi_volume:
                    # A little larger there: only what the firmware reads is written.
                    row = _volume(client, vm, config.efi_volume)
                    with ssh.remote_volume(
                        address, key, client.secret, config.efi_volume, str(row["format"]),
                        write=True,
                    ) as served:  # fmt: skip
                        disk = follow.at(served.socket)()
                        disk.write(0, variables.read_bytes()[: disk.size])
                        disk.flush()
                        disk.close()
                elif source.uefi:
                    told.append(NO_FIRMWARE)
                volumes = {d.key: d.volume for d in config.disks}
                there = _There(
                    client, vm, (address, key), [volumes[p] for p in places], fmt, source,
                    left, half_made,
                )  # fmt: skip
                told += follow.follow(task, name, feed, len(places), there, Path(work))
        except BaseException:
            _forget_sent(client, left)
            raise
        return {"vmid": vm.vmid, "name": name, "warnings": told}

    return job


@dataclass(slots=True)
class _There:
    """A new VM of the server, for its disks to be written."""

    client: PveClient
    vm: remote.RemoteVm
    login: tuple[str, str]
    volumes: list[str]
    format: str
    source: Source
    left: Leftovers
    half_made: Sent
    taken: set[str] = field(default_factory=set)

    @contextlib.contextmanager
    def write(self, disk: int) -> Iterator[follow.Writer]:
        with ssh.remote_volume(
            *self.login, self.client.secret, self.volumes[disk], self.format, write=True
        ) as served:
            yield follow.at(served.socket)

    def snapshot(self, state: follow.State, task: Task) -> None:
        name = follow.fitting(state.name, snaps.NAME, self.taken, 40)
        text = state.text
        if name != state.name:
            text = f"{state.name}\n{text}".strip()
        self.client.wait(snaps.take(self.client, self.vm, name, text, memory=False))

    def finish(self) -> None:
        path = f"{remote.path_of(self.vm)}/config"
        notes = self.source.notes
        self.client.put(path, {"description": notes} if notes else {"delete": "description"})
        self.left.last_step()
        self.left.removed(self.half_made.volume)

    def start(self) -> None:
        self.client.wait(remote.power(self.client, self.vm, "start"))


def _staged(source: Source, same: bool) -> int:
    """Bytes the storage where the disks wait has to hold, with the VM itself if it is there."""
    return source.used * (2 if same else 1)


def _straight(source: Source, backend: Backend, client: PveClient, node: str, storage: str) -> bool:
    """Whether the disks are written in those of the VM, for lack of room to wait there.

    Such a copy starts again when it is cut, so it is not the usual way.
    """
    if (
        source.feed is None
        or not backend.capabilities.follow_disks
        or client.is_token
        or client.username != "root@pam"
    ):
        return False
    staging = import_storage(client, node)
    return _staged(source, storage == staging.name) > staging.free


def to_server(
    source: Source,
    servers: Servers,
    server: Server,
    backend: Backend,
    config: Config,
    *,
    accepted_key: str | None,
    node: str,
    storage: str,
    bridge: str | None,
    name: str,
) -> Callable[[Task], dict[str, Any]]:
    """Check a copy to the server; the job makes it. Its disks go through this computer."""
    for value in (node, storage, *([bridge] if bridge else [])):
        remote.check_id(value)
    remote.check_name(name)
    client = servers.client(server.id)
    places = _places(source.disks)
    if source.followed or _straight(source, backend, client, node, storage):
        source.unlock()
        return _moved(
            source, servers, server, backend, accepted_key,
            node=node, storage=storage, bridge=bridge, name=name, places=places,
            space=work_folder(config),
        )  # fmt: skip
    space = working_space(config, source)
    staging = import_storage(client, node).name
    _room(client, node, staging, _staged(source, storage == staging))
    _room(client, node, storage, source.used)
    source.unlock()
    deliver, direct = sender(servers, server, backend, client, node, accepted_key)
    check_room(client, node, staging, source.used, direct=direct)

    form = _form(source, node=node, storage=storage, bridge=bridge, name=name, places=places)

    def job(task: Task) -> dict[str, Any]:
        told = [NO_TPM] if source.tpm else []
        left = task.leftovers

        def clear() -> None:
            shutil.rmtree(work, ignore_errors=True)
            _forget_sent(client, left)

        task.source, task.destination = source.host, client.host
        work = Path(left.done.get("work", ""))
        if not taken_up(task, source, work):
            _forget_sent(client, left)
            work = Path(tempfile.mkdtemp(prefix=".transfer-", dir=space))
            left.add_folder(work)
            stem = f"kvmstudio-{secrets.token_hex(6)}"
            left.mark(version=source.version, work=str(work), stem=stem, written=0, sent=[])
        stem = left.done["stem"]
        try:

            def send(file: Path, on_part: Callable[[float], None]) -> str:
                volume = f"{staging}:import/{file.name}"
                if all(s.volume != volume for s in left.sent):
                    left.add_sent(Sent(client.host, client.port, node, volume))
                return deliver(task, staging, file, on_part)

            share = 0.9 / len(source.disks)
            for i, (place, disk) in enumerate(zip(places, source.disks, strict=True)):
                image = work / f"{stem}-{i}.qcow2"
                if i < len(left.done["sent"]):
                    form[place] = f"{storage}:0,import-from={left.done['sent'][i]}"
                    image.unlink(missing_ok=True)
                    continue

                def converted(part: float, i: int = i) -> None:
                    task.report(share * (i + 0.4 * part), name)

                def uploaded(part: float, i: int = i) -> None:
                    task.report(share * (i + 0.4 + 0.6 * part), name)

                if i >= left.done["written"]:
                    converted(0)
                    disk.write(task, image, "qcow2", converted)
                    # It goes through this storage, often the system disk of the server.
                    check_room(client, node, staging, image.stat().st_size, direct=direct)
                    sync_file(image)
                    left.mark(written=i + 1)
                volume = send(image, uploaded)
                form[place] = f"{storage}:0,import-from={volume}"
                left.mark(sent=[*left.done["sent"], volume])
                image.unlink()
            if source.uefi:
                variables = work / f"{stem}-efi.raw"
                given = source.firmware(variables) if source.firmware else False
                if given:
                    volume = send(variables, lambda _p: None)
                    form["efidisk0"] += f",import-from={volume}"
                    form["efidisk0"] = form["efidisk0"].replace(f"{storage}:1", f"{storage}:0")
                elif given is False:
                    told.append(NO_FIRMWARE)
            task.report(0.92, name)
            task.enter("creating")
            left.last_step()
            # Not cancelled halfway: the server removes what it made if it fails.
            vmid = _create_there(client, node, form)
            if source.template:
                client.wait(client.post(f"/nodes/{node}/qemu/{vmid}/template"))
        except BaseException as exc:
            if not task.goes_on(exc):
                clear()
            raise
        clear()
        return {"vmid": vmid, "name": name, "warnings": told}

    return job


def _forget_sent(client: PveClient, left: Leftovers) -> None:
    """Remove from the server what waited there for the VM, or the VM half made.

    Now, or at the next connection if the server no longer answers.
    """
    for sent in list(left.sent):
        with contextlib.suppress(ApiException):
            _delete(client, sent.node, sent.volume)
            left.removed(sent.volume)


def _delete(client: PveClient, node: str, volume: str) -> None:
    kind, _, identifier = volume.partition(":")
    if kind != "vm":
        client.wait(client.delete(_content(node, volume)))
        return
    for vm in remote.list_vms(client):
        if vm.container or vm.node != node or vm.state != "shutoff":
            continue
        config = client.get(f"{remote.path_of(vm)}/config")
        given = remote.properties(str(config.get("smbios1", "")))[1].get("uuid")
        noted = str(config.get("description", "")).strip()
        if given == identifier and noted == follow.UNFINISHED:
            client.wait(remote.delete(client, vm))


def _content(node: str, volume: str) -> str:
    return f"/nodes/{node}/storage/{volume.partition(':')[0]}/content/{quote(volume, safe='')}"


def _create_there(client: PveClient, node: str, form: dict[str, Any]) -> int:
    """Under the next free number, or the one after when someone takes it first."""
    for last in (False, False, True):
        vmid = remote.next_id(client)
        try:
            # Writing the disks can leave a small server without an answer for minutes.
            client.wait(_creation(client, node, {**form, "vmid": vmid}), silence=RESTART_S)
            return vmid
        except ApiException as exc:
            if last or "already exists" not in exc.detail:
                raise
    raise AssertionError  # the last attempt returns or raises


def _creation(client: PveClient, node: str, form: dict[str, Any]) -> Any:
    """The task that makes the VM: a busy server may start it, and answer too late."""

    def tasks() -> set[str]:
        path, vmid = f"/nodes/{node}/tasks", form["vmid"]
        rows = client.get(path, vmid=vmid, typefilter="qmcreate", source="all") or []
        return {str(row["upid"]) for row in rows}

    before = tasks()
    try:
        return client.post(f"/nodes/{node}/qemu", form)
    except ApiException as exc:
        if exc.status < 500:
            raise
        since = time.monotonic()
        while time.monotonic() - since < TASK_SILENCE_S:
            time.sleep(RETRY_S)
            with contextlib.suppress(ApiException):
                if started := tasks() - before:
                    return started.pop()
        raise


def clean(client: PveClient) -> list[str]:
    """Remove what copies that were cut left on the server."""

    def delete(node: str, volume: str) -> None:
        try:
            _delete(client, node, volume)
        except ApiException as exc:
            if exc.code == "pve.unreachable":
                raise OSError(exc.detail) from exc  # kept for the next connection

    return unfinished.clean_there(client.host, client.port, delete)


def _bus_there(bus: str) -> remote.Bus:
    known: dict[DiskBus | str, remote.Bus] = {
        "virtio": "virtio", "scsi": "scsi", "sata": "sata", "ide": "ide",
    }  # fmt: skip
    return known.get(bus, "sata")  # Proxmox VE has no NVMe disks
