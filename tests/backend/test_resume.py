# ruff: noqa: F811 (fixtures of another file)
"""Copies between hypervisors, taken up after KVM Studio was closed or the server lost."""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import socket as socket_module
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from kvmstudio.backend.common import storage as storage_module
from kvmstudio.backend.common.storage import Storage
from kvmstudio.backend.errors import BackendError
from kvmstudio.backend.types import ServedDisk
from kvmstudio.errors import ApiException
from kvmstudio.pve import ssh, transfer
from kvmstudio.services import patience, unfinished

from .answers import code
from .fake_pve import FakePve
from .test_pve import (  # noqa: F401 (fixtures)
    SSH_KEY,
    Studio,
    _local_vm,
    _sha1,
    certificate,
    pve,
    served,
    studio,
)

MIB = 1024 * 1024
QEMU_NBD = shutil.which("qemu-nbd") or "qemu-nbd"


@pytest.fixture(autouse=True)
def at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(patience, "PATIENCE_S", 0)


def _cut_copy(studio: Studio) -> dict[str, Any]:
    (left,) = studio.http.get("/api/copies/unfinished").json()
    return dict(left)


def _take_up(studio: Studio, left: dict[str, Any]) -> dict[str, Any]:
    url = f"{left['path']}?resume={left['id']}"
    return studio.finish(studio.http.post(url, json=left["body"]))


def test_an_upload_is_taken_up(
    studio: Studio,
    pve: FakePve,
    library: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uuid = _local_vm(studio, library)
    base = studio.connect()
    there: dict[str, bytes] = {}
    starts: list[tuple[str, int]] = []

    def send(_a: str, _k: str, _p: str, volume: str, file: Path, on_sent: Any) -> None:
        starts.append((volume, len(there.get(volume, b""))))
        there[volume] = file.read_bytes()[: 4 if len(starts) == 1 else None]
        on_sent(len(there[volume]))
        if len(starts) == 1:
            raise ApiException(503, "pve.unreachable", "cut")

    monkeypatch.setattr(ssh, "host_key", lambda _address: SSH_KEY)
    monkeypatch.setattr(ssh, "send_file", send)
    monkeypatch.setattr(ssh, "file_sum", lambda _a, _k, _p, volume: _sha1(there[volume]))
    body = {"uuid": uuid, "node": "pve", "storage": "local", "name": "Web",
            "accepted_key": ssh.key_fingerprint(SSH_KEY)}  # fmt: skip
    task = studio.finish(studio.http.post(f"{base}/upload", json=body))
    assert (task["state"], task["error_code"]) == ("failed", "pve.unreachable")
    left = _cut_copy(studio)
    assert (left["kind"], left["target"]) == ("pve_upload", "Web")

    # Neither the next start nor the next connection removes what it needs.
    assert unfinished.clean_here(studio.backend) == []
    assert transfer.clean(_client(studio)) == []
    converted: list[Path] = []
    monkeypatch.setattr(
        studio.backend.storage, "copy_with_progress", lambda src, *_a: converted.append(src)
    )
    task = _take_up(studio, left)
    assert task["state"] == "done", (task["error_code"], task["error_detail"])
    assert starts == [(starts[0][0], 0), (starts[0][0], 4)]
    assert converted == []
    assert list(there.values()) == [b"local disk"]
    assert not list(library.glob(".transfer-*"))
    assert studio.http.get("/api/copies/unfinished").json() == []


def test_a_vm_that_ran_meanwhile_is_copied_from_the_start(
    studio: Studio,
    pve: FakePve,
    library: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uuid = _local_vm(studio, library)
    base = studio.connect()
    there: dict[str, bytes] = {}

    def send(_a: str, _k: str, _p: str, volume: str, file: Path, on_sent: Any) -> None:
        there[volume] = file.read_bytes()
        on_sent(len(there[volume]))
        if len(there) == 1:
            raise ApiException(503, "pve.unreachable", "cut")

    monkeypatch.setattr(ssh, "host_key", lambda _address: SSH_KEY)
    monkeypatch.setattr(ssh, "send_file", send)
    monkeypatch.setattr(ssh, "file_sum", lambda _a, _k, _p, volume: _sha1(there[volume]))
    body = {"uuid": uuid, "node": "pve", "storage": "local", "name": "Web",
            "accepted_key": ssh.key_fingerprint(SSH_KEY)}  # fmt: skip
    studio.finish(studio.http.post(f"{base}/upload", json=body))
    (library / "Web.qcow2").write_bytes(b"changed since")
    assert _take_up(studio, _cut_copy(studio))["state"] == "done"
    assert list(there.values()) == [b"local disk", b"changed since"]
    assert not list(library.glob(".transfer-*"))


@pytest.mark.parametrize("ran", [False, True])
def test_a_download_is_taken_up(
    studio: Studio, pve: FakePve, library: Path, served: list[tuple[str, ...]],
    monkeypatch: pytest.MonkeyPatch, ran: bool,
) -> None:  # fmt: skip
    pve.add(100, name="web", scsi0="local:100/a.qcow2,size=1G", scsi1="local:100/b.qcow2,size=1G")
    pve.tasks = [{"upid": "UPID:1", "type": "vzdump"}, {"upid": "UPID:0", "type": "qmstart"}]
    base = studio.connect()
    copy, held = studio.backend.storage.copy_served, []

    def cut(disk: ServedDisk, dest: Path, fmt: str, tell: Any, count: int, on_held: Any) -> None:
        held.append((dest.name, count))
        if len(held) == 2:
            on_held(5)
            raise ApiException(503, "pve.unreachable", "cut")
        copy(disk, dest, fmt, tell, count, on_held)

    monkeypatch.setattr(studio.backend.storage, "copy_served", cut)
    body = {"name": "Back", "accepted_key": ssh.key_fingerprint(SSH_KEY)}
    task = studio.finish(studio.http.post(f"{base}/vms/100/download", json=body))
    assert (task["state"], task["error_code"]) == ("failed", "pve.unreachable")
    if ran:
        pve.tasks.insert(0, {"upid": "UPID:2", "type": "qmstart"})
    task = _take_up(studio, _cut_copy(studio))
    assert task["state"] == "done", (task["error_code"], task["error_detail"])
    again = [("Back.qcow2", 0), ("Back-2.qcow2", 0)] if ran else [("Back-2.qcow2", 5)]
    assert held == [("Back.qcow2", 0), ("Back-2.qcow2", 0), *again]
    assert len(list((library / "Back").iterdir())) == 2


def test_a_copy_that_was_cut_is_given_up(
    studio: Studio, pve: FakePve, library: Path, served: list[tuple[str, ...]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    pve.add(100, name="web", scsi0="local:100/a.qcow2,size=1G")
    base = studio.connect()

    def cut(*_a: Any) -> None:
        raise ApiException(503, "pve.unreachable", "cut")

    monkeypatch.setattr(studio.backend.storage, "copy_served", cut)
    body = {"name": "Back", "accepted_key": ssh.key_fingerprint(SSH_KEY)}
    studio.finish(studio.http.post(f"{base}/vms/100/download", json=body))
    assert (library / "Back").is_dir()
    url = f"/api/copies/unfinished/{_cut_copy(studio)['id']}"
    assert studio.http.delete(url).status_code == 204
    assert not (library / "Back").exists()
    assert code(studio.http.delete(url)) == "copy.not_found"


def test_the_disks_of_a_vm_that_was_made_are_never_given_up(
    studio: Studio, pve: FakePve, library: Path, served: list[tuple[str, ...]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """Killed right after the VM is made: its folder is no longer the one of a copy."""
    pve.add(100, name="web", scsi0="local:100/a.qcow2,size=1G")
    base = studio.connect()
    seen: list[list[unfinished.Leftovers]] = []
    create = studio.backend.creation.create

    def look(*args: Any, **named: Any) -> str:
        files = [unfinished._read(p.open(), p.stem) for p in unfinished.folder().glob("*.json")]
        seen.append([f for f in files if f is not None])
        return create(*args, **named)

    monkeypatch.setattr(studio.backend.creation, "create", look)
    body = {"name": "Back", "accepted_key": ssh.key_fingerprint(SSH_KEY)}
    assert studio.finish(studio.http.post(f"{base}/vms/100/download", json=body))["state"] == "done"
    assert [f.asked for files in seen for f in files] == [None]


def _client(studio: Studio) -> Any:
    servers = studio.http.app.state.pve_servers  # type: ignore[attr-defined]
    return servers.client(servers.all()[0].id)


@pytest.fixture
def disk(tmp_path: Path) -> Iterator[tuple[Path, Path]]:
    """A disk of 9 MiB with holes, and the socket it is served on."""
    raw, socket = tmp_path / "a.raw", tmp_path / "nbd"
    with raw.open("wb") as file:
        file.truncate(9 * MIB)
        for at in (0, 3, 8):
            file.seek(at * MIB)
            file.write(bytes(range(1, 251)) * 2000)
    server = subprocess.Popen(  # noqa: S603
        [QEMU_NBD, "--read-only", "--persistent", f"--socket={socket}", "-f", "raw", str(raw)]
    )
    for _ in range(200):
        if socket.exists():
            break
        time.sleep(0.02)
    yield raw, socket
    server.terminate()
    server.wait(10)


@pytest.mark.skipif(shutil.which("qemu-nbd") is None, reason="no qemu-nbd")
@pytest.mark.parametrize("fmt", ["qcow2", "vmdk"])
def test_a_disk_is_written_from_the_last_part_that_is_safe(
    disk: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fmt: str
) -> None:
    raw, socket = disk
    monkeypatch.setattr(storage_module, "SEGMENT", 2 * MIB)
    dest, held = tmp_path / f"b.{fmt}", [0]

    def stop(part: float) -> None:
        if part > 0.5:
            raise ApiException(503, "pve.unreachable", "cut")

    with pytest.raises(ApiException):
        Storage().copy_served(ServedDisk(socket=socket), dest, fmt, stop, 0, held.append)
    assert held == [0, 2 * MIB, 4 * MIB]
    parts: list[float] = []
    Storage().copy_served(ServedDisk(socket=socket), dest, fmt, parts.append, held[-1], held.append)
    assert held[3:] == [6 * MIB, 8 * MIB, 9 * MIB]
    assert min(parts) >= 4 / 9
    same = subprocess.run(  # noqa: S603
        ["qemu-img", "compare", "-f", "raw", "-F", fmt, str(raw), str(dest)],  # noqa: S607
        check=False,
    )
    assert same.returncode == 0
    # A file that was damaged meanwhile is made again.
    dest.write_bytes(b"nothing")
    held.clear()
    Storage().copy_served(ServedDisk(socket=socket), dest, fmt, parts.append, 4 * MIB, held.append)
    assert held[0] == 2 * MIB


@pytest.mark.skipif(shutil.which("qemu-nbd") is None, reason="no qemu-nbd")
def test_a_disk_on_a_port_is_only_read_with_its_key(tmp_path: Path) -> None:
    """As on Windows, where ssh brings the disk to a port that any program reaches."""
    raw, keys, others = tmp_path / "a.raw", tmp_path / "keys", tmp_path / "others"
    raw.write_bytes(bytes(range(256)) * 4096)
    for folder, key in ((keys, "11" * 32), (others, "22" * 32)):
        folder.mkdir()
        (folder / "keys.psk").write_text(f"kvmstudio:{key}\n")
    port = ssh._free_port()
    server = subprocess.Popen(  # noqa: S603
        [QEMU_NBD, "--object", f"tls-creds-psk,id=key,endpoint=server,dir={keys}",
         "--tls-creds", "key", "--read-only", "--persistent", "--bind=127.0.0.1",
         f"--port={port}", "-f", "raw", str(raw)]
    )  # fmt: skip
    try:
        for _ in range(200):
            with contextlib.suppress(OSError), socket_module.create_connection(("127.0.0.1", port)):
                break
            time.sleep(0.02)
        dest = tmp_path / "b.raw"
        Storage().copy_served(
            ServedDisk(port=port, keys=keys, key_name="kvmstudio"),
            dest, "raw", lambda _part: None, 0, lambda _held: None,
        )  # fmt: skip
        assert dest.read_bytes() == raw.read_bytes()
        with pytest.raises(BackendError):
            Storage().copy_served(
                ServedDisk(port=port, keys=others, key_name="kvmstudio"),
                tmp_path / "c.raw", "raw", lambda _part: None, 0, lambda _held: None,
            )  # fmt: skip
    finally:
        server.terminate()
        server.wait(10)


def _process(program: str, argument: str) -> int | None:
    """The process of a program given this argument."""
    for command in Path("/proc").glob("[0-9]*/cmdline"):
        with contextlib.suppress(OSError):
            arguments = command.read_text().split("\0")
            if Path(arguments[0]).name == program and argument in arguments:
                return int(command.parent.name)
    return None


def _signal(socket: Path, which: signal.Signals) -> None:
    """To what serves the disk, which then stops answering."""
    server = _process("qemu-nbd", f"--socket={socket}")
    assert server is not None
    os.kill(server, which)


@pytest.mark.skipif(shutil.which("qemu-nbd") is None, reason="no qemu-nbd")
def test_a_copy_does_not_go_on_without_us(disk: tuple[Path, Path], tmp_path: Path) -> None:
    """Killed, KVM Studio takes qemu-img with it: it would keep the file locked."""
    _raw, socket = disk
    _signal(socket, signal.SIGSTOP)
    script = (
        "import sys; from pathlib import Path; from kvmstudio.backend.common import qemu_img; "
        "qemu_img.convert_progress(sys.argv[1], None, Path(sys.argv[2]), 'qcow2', lambda p: None)"
    )
    served = f"nbd+unix:///?socket={socket}"
    package = Path(storage_module.__file__).parents[3]
    copy = subprocess.Popen(  # noqa: S603
        [sys.executable, "-c", script, served, str(tmp_path / "b.qcow2")],
        env={**os.environ, "PYTHONPATH": str(package)},
    )

    def wait(wanted: bool) -> None:
        for _ in range(200):
            if (_process("qemu-img", served) is not None) is wanted:
                return
            time.sleep(0.02)
        raise AssertionError(wanted)

    try:
        wait(True)
        copy.kill()
        copy.wait()
        wait(False)
    finally:
        _signal(socket, signal.SIGCONT)
