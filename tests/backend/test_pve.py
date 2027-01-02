"""Proxmox VE servers, on a small server answering like one (fake_pve)."""

from __future__ import annotations

import hashlib
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from kvmstudio.app import create_app
from kvmstudio.backend.types import DiskRef, ServedDisk
from kvmstudio.config import Config
from kvmstudio.errors import ApiException
from kvmstudio.pve import client as pve_client
from kvmstudio.pve import ssh, transfer, upload
from kvmstudio.pve import vms as remote
from kvmstudio.pve.servers import Servers
from kvmstudio.services import follow, patience
from kvmstudio.services.unfinished import Leftovers, Sent

from .answers import code
from .conftest import TOKEN
from .fake_backend import FakeBackend
from .fake_pve import PASSWORD, FakePve

AUTH = {"Authorization": f"Bearer {TOKEN}"}
SSH_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"


@pytest.fixture(scope="module")
def certificate(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("pve-cert")


@pytest.fixture
def pve(tmp_path: Path, certificate: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FakePve]:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(pve_client, "_TASK_POLL", 0.01)

    def no_ssh(address: str) -> str:
        raise ApiException(503, "pve.ssh_unreachable", address)

    monkeypatch.setattr(ssh, "host_key", no_ssh)
    fake = FakePve(certificate)
    yield fake
    fake.close()


class Studio:
    def __init__(self, config: Config, frontend_dir: Path, pve: FakePve) -> None:
        self.backend = FakeBackend()
        self.pve = pve
        app = create_app(config, self.backend, TOKEN, mode="web", frontend_dir=frontend_dir)
        self.http = TestClient(app, base_url="http://127.0.0.1", headers=AUTH)

    def sign_in(self, **values: Any) -> Any:
        body = {"host": "127.0.0.1", "port": self.pve.port, "username": "root",
                "password": PASSWORD, **values}  # fmt: skip
        return self.http.post("/api/pve/servers", json=body)

    def connect(self, **values: Any) -> str:
        shown = self.sign_in(**values).json()["error"]["detail"]
        answer = self.sign_in(accepted_fingerprint=shown, **values)
        assert answer.status_code == 201, answer.text
        return f"/api/pve/servers/{answer.json()['id']}"

    def finish(self, answer: Any) -> dict[str, Any]:
        assert answer.status_code == 202, answer.text
        for _ in range(500):
            task: dict[str, Any] = self.http.get(f"/api/tasks/{answer.json()['id']}").json()
            if task["state"] != "running":
                return task
            time.sleep(0.01)
        raise AssertionError("the task never ends")


@pytest.fixture
def studio(lib_config: Config, frontend_dir: Path, pve: FakePve) -> Studio:
    return Studio(lib_config, frontend_dir, pve)


def test_nothing_is_sent_to_an_unknown_server(studio: Studio, pve: FakePve) -> None:
    refused = studio.sign_in()
    assert (refused.status_code, code(refused)) == (409, "pve.unknown_certificate")
    assert refused.json()["error"]["detail"] == pve_client.fingerprint(pve.cert.read_text())
    assert code(studio.sign_in(accepted_fingerprint="AA:BB")) == "pve.unknown_certificate"
    assert pve.requests == []
    assert studio.http.get("/api/pve/servers").json() == []


def test_the_password_is_never_written(studio: Studio, pve: FakePve) -> None:
    base = studio.connect()
    path = Servers().path()
    assert path.stat().st_mode & 0o777 == 0o600
    assert PASSWORD not in path.read_text()
    assert "abc" not in path.read_text()  # the ticket
    # Known now: the certificate is not asked again, a wrong password is told.
    assert studio.sign_in().status_code == 201
    assert code(studio.sign_in(password="no")) == "pve.login_failed"
    assert len(studio.http.get("/api/pve/servers").json()) == 1

    assert studio.http.post(f"{base}/disconnect").status_code == 204
    assert code(studio.http.get(f"{base}/vms")) == "pve.signed_out"
    assert studio.http.delete(base).status_code == 204
    assert studio.http.get("/api/pve/servers").json() == []


def test_another_certificate_is_refused_and_told(
    studio: Studio, pve: FakePve, tmp_path: Path
) -> None:
    studio.connect()
    other = FakePve(tmp_path / "other")
    try:
        text = Servers().path().read_text()
        Servers().path().write_text(text.replace(str(pve.port), str(other.port)))
        assert code(studio.sign_in(port=other.port)) == "pve.certificate_changed"
        assert other.requests == []
    finally:
        other.close()


def test_a_second_factor_is_asked(studio: Studio, pve: FakePve) -> None:
    pve.otp = "123456"
    shown = studio.sign_in().json()["error"]["detail"]
    assert code(studio.sign_in(accepted_fingerprint=shown)) == "pve.otp_required"
    wrong = studio.sign_in(accepted_fingerprint=shown, otp="000000")
    assert code(wrong) == "pve.login_failed"
    assert studio.sign_in(accepted_fingerprint=shown, otp="123456").status_code == 201


def test_vms_are_listed_and_driven(studio: Studio, pve: FakePve) -> None:
    pve.add(100, name="web")
    pve.add(101, name="base", template=1)
    base = studio.connect()
    listed = studio.http.get(f"{base}/vms").json()
    assert [(v["vmid"], v["name"], v["state"], v["template"]) for v in listed] == [
        (100, "web", "shutoff", False),
        (101, "base", "shutoff", True),
    ]
    assert studio.http.post(f"{base}/vms/100/power", json={"action": "start"}).status_code == 204
    assert pve.status[100] == "running"
    refused = studio.http.post(f"{base}/vms/101/power", json={"action": "start"})
    assert code(refused) == "template.read_only"
    assert code(studio.http.delete(f"{base}/vms/100")) == "vm.not_shut_off"
    studio.http.post(f"{base}/vms/100/power", json={"action": "poweroff"})
    assert studio.http.delete(f"{base}/vms/100").status_code == 204
    assert 100 not in pve.vms
    assert code(studio.http.get(f"{base}/vms/100")) == "pve.no_vm"


def test_a_failed_task_of_the_server_is_an_error(studio: Studio, pve: FakePve) -> None:
    pve.add(100)
    pve.task_result = "no such disk"
    base = studio.connect()
    refused = studio.http.post(f"{base}/vms/100/power", json={"action": "start"})
    assert (refused.status_code, code(refused)) == (409, "pve.task_failed")
    assert refused.json()["error"]["detail"] == "no such disk"


def test_a_vm_is_created(studio: Studio, pve: FakePve) -> None:
    base = studio.connect()
    node = studio.http.get(f"{base}/nodes/pve").json()
    assert node["bridges"] == ["vmbr0"]
    assert node["isos"] == ["local:iso/debian.iso"]
    body = {
        "node": "pve",
        "name": "new-vm",
        "ostype": "win11",
        "memory_mib": 4096,
        "cores": 4,
        "storage": "local",
        "disk_gib": 64,
        "bridge": "vmbr0",
        "iso": "local:iso/debian.iso",
        "uefi": True,
        "secure_boot": True,
        "tpm": True,
    }
    made = studio.http.post(f"{base}/vms", json=body)
    assert made.status_code == 201, made.text
    (form,) = pve.called("POST", "/nodes/pve/qemu")
    assert form["scsi0"] == "local:64"
    assert form["ide2"] == "local:iso/debian.iso,media=cdrom"
    assert form["boot"] == "order=scsi0;ide2"
    assert form["efidisk0"] == "local:1,efitype=4m,pre-enrolled-keys=1"
    assert form["net0"] == "virtio,bridge=vmbr0"
    assert form["vga"] == "std,clipboard=vnc"
    # Nothing slips into a property string.
    for field, value in (("bridge", "vmbr0,firewall=0"), ("storage", "a:b"), ("name", "a b"),
                         ("iso", "local:x,file=/etc/shadow")):  # fmt: skip
        assert studio.http.post(f"{base}/vms", json={**body, field: value}).status_code == 422
    assert len(pve.called("POST", "/nodes/pve/qemu")) == 1


def test_settings_and_clipboard(studio: Studio, pve: FakePve) -> None:
    pve.add(100, vga="qxl,memory=32", scsi0="local:100/a.qcow2,size=4G",
            ide2="none,media=cdrom", net0="virtio=AA:BB:CC:DD:EE:FF,bridge=vmbr0")  # fmt: skip
    base = studio.connect()
    seen = studio.http.get(f"{base}/vms/100").json()
    assert seen["disks"] == [{"key": "scsi0", "volume": "local:100/a.qcow2", "size": "4G"}]
    assert (seen["bridges"], seen["clipboard"]) == (["vmbr0"], False)
    change = {"name": "renamed", "memory_mib": 1024, "cores": 1, "digest": seen["digest"]}
    assert studio.http.put(f"{base}/vms/100", json=change).status_code == 204
    assert pve.vms[100]["name"] == "renamed"
    stale = studio.http.put(f"{base}/vms/100", json={**change, "digest": "old"})
    assert code(stale) == "pve.refused"
    assert studio.http.post(f"{base}/vms/100/clipboard").status_code == 204
    assert pve.vms[100]["vga"] == "type=std,memory=32,clipboard=vnc"


def test_a_console_key_is_good_once(studio: Studio, pve: FakePve) -> None:
    pve.add(100, status="running")
    base = studio.connect()
    given = studio.http.post(f"{base}/vms/100/console").json()
    assert given["password"] == "once"
    tickets: remote.ConsoleTickets = studio.http.app.state.pve_tickets  # type: ignore[attr-defined]
    assert tickets.take("nope", "x") is None
    ticket = tickets.take(given["key"], base.rpartition("/")[2])
    assert ticket is not None
    assert ticket.path == ("/nodes/pve/qemu/100/vncwebsocket?port=5900&vncticket=PVEVNC%3Ax%2F%2B")
    assert tickets.take(given["key"], base.rpartition("/")[2]) is None


def _local_vm(studio: Studio, library: Path, **values: Any) -> str:
    disk = library / "Web.qcow2"
    disk.write_bytes(b"local disk")
    ref = DiskRef("disk", "file", str(disk), "vda", False, (), "qcow2")
    return studio.backend.state.add_vm("Web", disks=[ref], **values).uuid


def test_a_vm_goes_to_the_server(studio: Studio, pve: FakePve, library: Path) -> None:
    uuid = _local_vm(studio, library)
    base = studio.connect()
    body = {"uuid": uuid, "node": "pve", "storage": "local", "bridge": "vmbr0", "name": "Web"}
    task = studio.finish(studio.http.post(f"{base}/upload", json=body))
    assert task["state"] == "done", task
    (form,) = pve.called("POST", "/nodes/pve/qemu")
    slot = form["boot"].removeprefix("order=")
    assert form[slot].startswith("local:0,import-from=local:import/kvmstudio-")
    assert pve.uploads == {}  # what was sent is removed once imported
    assert not list(library.glob(".transfer-*"))
    assert (library / "Web.qcow2").read_bytes() == b"local disk"

    pve.content = "images"
    refused = studio.http.post(f"{base}/upload", json=body)
    assert code(refused) == "pve.no_import_storage"
    studio.backend.state.vm(uuid).state = "running"
    assert code(studio.http.post(f"{base}/upload", json=body)) == "vm.not_shut_off"


def test_without_room_to_wait_the_disks_go_straight_in_those_of_the_vm(
    studio: Studio, pve: FakePve, library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    uuid, base = _local_vm(studio, library), studio.connect()
    straight: list[str] = []

    def moved(*_args: Any, name: str, **_named: Any) -> Any:
        straight.append(name)
        return lambda _task: {}

    monkeypatch.setattr(transfer, "_moved", moved)
    body = {"uuid": uuid, "node": "pve", "storage": "local", "bridge": "vmbr0", "name": "Web"}
    facts = studio.http.get("/api/copies/facts", params={"vm": uuid}).json()
    assert (facts["tpm"], facts["free"] > 0) == (False, True)
    # The disk waits there, then is copied: twice its size.
    size = facts["needed"]
    for free, expected in ((2 * size, []), (2 * size - 1, ["Web"])):
        pve.free = free
        studio.finish(studio.http.post(f"{base}/upload", json=body))
        assert straight == expected


@pytest.mark.parametrize("direct", [True, False])
def test_the_room_asked_for_is_the_one_the_way_takes_before_the_disk_is_converted(
    studio: Studio,
    pve: FakePve,
    library: Path,
    monkeypatch: pytest.MonkeyPatch,
    direct: bool,
) -> None:
    uuid, base = _local_vm(studio, library), studio.connect()
    size = studio.http.get("/api/copies/facts", params={"vm": uuid}).json()["needed"]
    monkeypatch.setattr(transfer, "_straight", lambda *_args: False)
    monkeypatch.setattr(transfer, "_room", lambda *_args: None)
    monkeypatch.setattr(transfer, "sender", lambda *_args: (lambda *_a: "", direct))
    pve.free = 2 * size - 1
    body = {"uuid": uuid, "node": "pve", "storage": "local-lvm", "name": "Web"}
    answer = studio.http.post(f"{base}/upload", json=body)
    # Over SSH the file goes to its storage at once; otherwise Proxmox VE holds it twice.
    if direct:
        assert answer.status_code == 202
    else:
        assert code(answer) == "pve.no_space_there"


@pytest.mark.parametrize(
    "answer", [(503, "pve.unreachable", "timed out"), (502, "pve.refused", "Broken pipe")]
)
def test_a_server_silent_while_it_writes_the_disks_is_waited_for(
    studio: Studio, pve: FakePve, library: Path, monkeypatch: pytest.MonkeyPatch,
    answer: tuple[int, str, str],
) -> None:  # fmt: skip
    # Both seen for real: the VM was there a moment after KVM Studio had given up.
    uuid, base, now = _local_vm(studio, library), studio.connect(), [0.0]
    clock = SimpleNamespace(
        monotonic=lambda: now[0], sleep=lambda _s: now.__setitem__(0, now[0] + 60), time=time.time
    )
    real, posted = pve_client.PveClient.get, pve_client.PveClient.post
    making: list[str] = []

    def post(self: pve_client.PveClient, path: str, *args: Any, **query: Any) -> Any:
        making.extend([path] if path.endswith("/qemu") else [])
        return posted(self, path, *args, **query)

    def get(self: pve_client.PveClient, path: str, **query: Any) -> Any:
        if making and now[0] < 500:
            raise ApiException(*answer)
        return real(self, path, **query)

    monkeypatch.setattr(pve_client, "time", clock)
    monkeypatch.setattr(pve_client.PveClient, "get", get)
    monkeypatch.setattr(pve_client.PveClient, "post", post)
    body = {"uuid": uuid, "node": "pve", "storage": "local", "name": "Web"}
    task = studio.finish(studio.http.post(f"{base}/upload", json=body))
    assert (task["state"], now[0] >= 500) == ("done", True), task


def test_a_vm_whose_creation_is_answered_too_late_is_found_again(
    studio: Studio, pve: FakePve, library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Seen for real: what was sent was deleted while the server made the VM with it.
    monkeypatch.setattr(transfer, "RETRY_S", 0.01)
    uuid, base, pve.late = _local_vm(studio, library), studio.connect(), True
    body = {"uuid": uuid, "node": "pve", "storage": "local", "name": "Web"}
    task = studio.finish(studio.http.post(f"{base}/upload", json=body))
    assert task["state"] == "done", task
    assert [vm["name"] for vm in pve.vms.values()].count("Web") == 1


def test_a_failed_upload_leaves_nothing(studio: Studio, pve: FakePve, library: Path) -> None:
    uuid = _local_vm(studio, library)
    base = studio.connect()
    pve.task_result = "import failed"
    body = {"uuid": uuid, "node": "pve", "storage": "local", "name": "Web"}
    task = studio.finish(studio.http.post(f"{base}/upload", json=body))
    assert task["state"] == "failed"
    assert pve.uploads == {}
    assert not list(library.glob(".transfer-*"))


def test_an_upload_cut_on_the_way_starts_again(
    studio: Studio, pve: FakePve, library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    uuid = _local_vm(studio, library)
    base = studio.connect()
    monkeypatch.setattr(upload, "UPLOAD_PAUSES", [0])
    real = pve_client.PveClient.upload
    cuts: list[int] = []

    def cut_once(self: pve_client.PveClient, *args: Any, **named: Any) -> Any:
        if not cuts:
            cuts.append(1)
            raise pve_client.unreachable("pve", 8006, BrokenPipeError())
        return real(self, *args, **named)

    monkeypatch.setattr(pve_client.PveClient, "upload", cut_once)
    body = {"uuid": uuid, "node": "pve", "storage": "local", "name": "Web"}
    task = studio.finish(studio.http.post(f"{base}/upload", json=body))
    assert task["state"] == "done", task

    monkeypatch.setattr(upload, "UPLOAD_PAUSES", [])
    cuts.clear()
    task = studio.finish(studio.http.post(f"{base}/upload", json=body))
    assert (task["state"], task["error_code"]) == ("failed", "pve.upload_cut")


def _sha1(data: bytes) -> str:
    return hashlib.sha1(data, usedforsecurity=False).hexdigest()


def test_a_disk_sent_over_ssh_goes_on_where_it_was_cut(
    studio: Studio, pve: FakePve, library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    uuid = _local_vm(studio, library)
    base = studio.connect()
    there: dict[str, bytes] = {}
    starts: list[int] = []

    def send(address: str, key: str, password: str, volume: str, file: Path, on_sent: Any) -> None:
        assert (address, key, password) == ("127.0.0.1", SSH_KEY, PASSWORD)
        starts.append(len(there.get(volume, b"")))
        there[volume] = file.read_bytes()[: 4 if len(starts) == 1 else None]
        on_sent(len(there[volume]))
        if len(starts) == 1:
            raise ApiException(503, "pve.unreachable", "cut")

    monkeypatch.setattr(patience, "RETRY_S", 0.01)
    monkeypatch.setattr(ssh, "host_key", lambda _address: SSH_KEY)
    monkeypatch.setattr(ssh, "send_file", send)
    monkeypatch.setattr(ssh, "file_sum", lambda _a, _k, _p, volume: _sha1(there[volume]))
    body = {"uuid": uuid, "node": "pve", "storage": "local", "name": "Web"}
    asked = studio.http.post(f"{base}/upload", json=body)
    assert code(asked) == "pve.ssh_unknown"
    body["accepted_key"] = ssh.key_fingerprint(SSH_KEY)
    task = studio.finish(studio.http.post(f"{base}/upload", json=body))
    assert task["state"] == "done", task
    assert starts == [0, 4]
    assert list(there.values()) == [b"local disk"]

    monkeypatch.setattr(ssh, "file_sum", lambda *_args: "another")
    task = studio.finish(studio.http.post(f"{base}/upload", json=body))
    assert (task["state"], task["error_code"]) == ("failed", "pve.damaged")


def test_the_server_writes_a_file_from_where_it_stands(tmp_path: Path) -> None:
    """The script of the server, run here with a stand-in for its storages."""
    tools, file = tmp_path / "bin", tmp_path / "a file.qcow2"
    tools.mkdir()
    (tools / "perl").write_text(f"#!/bin/sh\necho '{file}'\n")
    (tools / "perl").chmod(0o755)

    def run(data: bytes) -> bytes:
        return subprocess.run(  # noqa: S602 - as sshd runs it
            ssh._write_script("local:import/x"), shell=True, input=data, capture_output=True,
            env={"PATH": f"{tools}:/usr/bin:/bin"}, timeout=20, check=True,
        ).stdout  # fmt: skip

    block = b"a" * 2**20
    # It goes on from a whole block: what was cut in the middle of one is sent again.
    assert run(block + b"cut ") == b"0\n"
    assert run(b"whole") == b"1048576\n"
    assert file.read_bytes() == block + b"whole"


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[tuple[str, ...]]:
    asked: list[tuple[str, ...]] = []

    @contextmanager
    def volume(address: str, key: str, password: str, name: str, fmt: str) -> Iterator[ServedDisk]:
        asked.append((address, key, password, name, fmt))
        if "broken" in name:
            raise ApiException(502, "pve.ssh_failed", "gone")
        file = tmp_path / "served"
        file.write_bytes(b"remote disk")
        yield ServedDisk(socket=file)

    def send(_a: str, _k: str, _p: str, volume: str, file: Path, on_sent: Any) -> None:
        sent[volume] = file.read_bytes()
        on_sent(len(sent[volume]))

    sent: dict[str, bytes] = {}
    monkeypatch.setattr(ssh, "send_file", send)
    monkeypatch.setattr(ssh, "file_sum", lambda _a, _k, _p, volume: _sha1(sent[volume]))
    monkeypatch.setattr(ssh, "remote_volume", volume)
    monkeypatch.setattr(ssh, "host_key", lambda _address: SSH_KEY)
    return asked


def test_a_vm_comes_from_the_server(
    studio: Studio, pve: FakePve, library: Path, served: list[tuple[str, ...]]
) -> None:
    pve.add(100, name="web", ostype="l26", scsi0="local:100/a.qcow2,size=1G",
            net0="virtio=AA:BB:CC:DD:EE:FF,bridge=vmbr0")  # fmt: skip
    base = studio.connect()
    body = {"name": "From PVE"}
    asked = studio.http.post(f"{base}/vms/100/download", json=body)
    assert code(asked) == "pve.ssh_unknown"
    assert asked.json()["error"]["detail"] == f"{ssh.key_fingerprint(SSH_KEY)} 127.0.0.1"
    body["accepted_key"] = ssh.key_fingerprint(SSH_KEY)
    task = studio.finish(studio.http.post(f"{base}/vms/100/download", json=body))
    assert task["state"] == "done", task
    assert served == [("127.0.0.1", SSH_KEY, PASSWORD, "local:100/a.qcow2", "qcow2")]
    assert (library / "From PVE" / "From PVE.qcow2").read_bytes() == b"remote disk"
    assert [v.name for v in studio.backend.vms.summaries()] == ["From PVE"]
    # Same name again, then a running VM.
    assert code(studio.http.post(f"{base}/vms/100/download", json=body)) == "vm.exists"
    pve.status[100] = "running"
    assert code(studio.http.post(f"{base}/vms/100/download", json=body)) == "vm.not_shut_off"


def test_a_failed_download_leaves_nothing(
    studio: Studio, pve: FakePve, library: Path, served: list[tuple[str, ...]]
) -> None:
    pve.add(100, scsi0="local:100/broken.qcow2")
    base = studio.connect()
    body = {"name": "Lost", "accepted_key": ssh.key_fingerprint(SSH_KEY)}
    task = studio.finish(studio.http.post(f"{base}/vms/100/download", json=body))
    assert task["state"] == "failed"
    assert not (library / "Lost").exists()
    assert studio.backend.vms.summaries() == []


@pytest.mark.parametrize("host", ["-oProxyCommand=x", "a b", "h/x", "", "user@host"])
def test_a_server_name_is_only_a_name(studio: Studio, host: str) -> None:
    assert code(studio.sign_in(host=host)) == "pve.bad_host"


def test_the_export_of_a_volume_ends_with_the_connection(tmp_path: Path) -> None:
    """The script of the server, run here with stand-ins for its tools."""
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "perl").write_text('#!/bin/sh\nprintf %s "$4" > "$OUT/volume"; echo /dev/disk\n')
    (tools / "qemu-nbd").write_text(
        '#!/bin/sh\nsleep 15 > /dev/null 2>&1 & echo $! > "$DIR/pid"; cp "$DIR/pid" "$OUT/pid"\n'
    )
    for tool in tools.iterdir():
        tool.chmod(0o755)
    folder = tmp_path / "remote"
    volume = "local:100/a'; touch /tmp/no; '.qcow2"
    env = {"PATH": f"{tools}:/usr/bin:/bin", "OUT": str(tmp_path), "DIR": str(folder)}
    done = subprocess.run(  # noqa: S602 - as sshd runs it
        ssh._remote_script(str(folder), volume, "qcow2"),
        shell=True,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=20,
        check=False,
    )
    assert done.stdout == b"ready\n", done.stderr
    assert (tmp_path / "volume").read_text() == volume
    assert not folder.exists()
    stat = Path("/proc") / (tmp_path / "pid").read_text().strip() / "stat"

    def running() -> bool:
        try:
            # Killed but not reaped (Z) is ended too: a container may have no init.
            return stat.read_text().rsplit(")", 1)[1].split()[0] != "Z"
        except (FileNotFoundError, ProcessLookupError):
            return False

    for _ in range(100):
        if not running():
            break
        time.sleep(0.02)
    assert not running()


@pytest.mark.skipif(sys.platform == "win32", reason="what a server runs")
def test_a_server_lets_go_when_the_network_is_cut(tmp_path: Path) -> None:
    tools, held = tmp_path / "bin", tmp_path / "disk"
    tools.mkdir()
    (tools / "perl").write_text(f"#!/bin/sh\nprintf %s {held}\n")
    (tools / "qemu-nbd").write_text("#!/bin/sh\n")
    for tool in tools.iterdir():
        tool.chmod(0o755)
    env = {"PATH": f"{tools}:/usr/bin:/bin"}

    def run(script: str) -> subprocess.Popen[bytes]:
        pipe = subprocess.PIPE
        return subprocess.Popen(  # noqa: S602 - as sshd runs it
            script, shell=True, env=env, stdin=pipe, stdout=pipe, executable="/bin/bash"
        )

    # A disk served stops being so once nothing is heard, though its input stays open.
    folder = tmp_path / "remote"
    script = ssh._remote_script(str(folder), "local:1/a.raw", "raw")
    with run(script.replace(f"-t {ssh._SILENCE_S}", "-t 1")) as served:
        assert served.stdin is not None
        for _ in range(3):
            time.sleep(0.6)
            served.stdin.write(b"\n")
            served.stdin.flush()
        assert served.poll() is None
        assert folder.exists()
        served.wait(timeout=10)
    assert not folder.exists()

    # A file left half sent: the next one ends the writer that still waits.
    with run(ssh._write_script("local:import/a.raw")) as first:
        assert first.stdin is not None
        assert first.stdout is not None
        assert first.stdout.readline() == b"0\n"
        first.stdin.write(b"x" * 1500000)
        first.stdin.flush()
        for _ in range(100):
            if held.stat().st_size == ssh.BLOCK:
                break
            time.sleep(0.05)
        with run(ssh._write_script("local:import/a.raw")) as second:
            out, _ = second.communicate(b"y" * 10, timeout=10)
        assert out == f"{ssh.BLOCK}\n".encode()
        assert first.wait(timeout=10) != 0
    assert held.read_bytes() == b"x" * ssh.BLOCK + b"y" * 10


@pytest.mark.skipif(sys.platform == "win32", reason="a script stands for ssh")
def test_a_disk_is_served_again_once_the_server_is_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls, heard = tmp_path / "calls", tmp_path / "heard"
    # Cut, then away for two tries, then there.
    program = tmp_path / "ssh"
    program.write_text(
        f"#!/bin/sh\necho x >> {calls}\n"
        f"case $(wc -l < {calls}) in\n"
        "1) echo ready; exit 255;;\n2|3) exit 255;;\n"
        f"*) echo ready; exec cat > {heard};;\nesac\n"
    )
    program.chmod(0o755)
    monkeypatch.setattr(ssh, "_tool", lambda _name: str(program))
    monkeypatch.setattr(ssh, "RETRY_S", 0.02)
    monkeypatch.setattr(ssh, "_BEAT_S", 0.0)
    with ssh.remote_volume("server", SSH_KEY, "x", "local:1/a.raw", "raw", write=True):
        for _ in range(200):
            if heard.exists() and heard.read_bytes():
                break
            time.sleep(0.05)
        assert heard.read_bytes().startswith(b"\n")
    assert calls.read_text().count("x") == 4


def test_a_vm_goes_from_a_server_to_another(
    studio: Studio, pve: FakePve, tmp_path_factory: pytest.TempPathFactory,
    served: list[tuple[str, ...]], library: Path,
) -> None:  # fmt: skip
    pve.add(100, name="web", ostype="win11", cores=2, sockets=2, memory=4096, bios="ovmf",
            efidisk0="local:100/efi.raw,size=1M", virtio0="local:100/a.qcow2,size=1G",
            net0="e1000=AA:BB:CC:DD:EE:FF,bridge=vmbr0")  # fmt: skip
    other = FakePve(tmp_path_factory.mktemp("other-cert"))
    try:
        source = studio.connect()
        target = studio.connect(port=other.port).rpartition("/")[2]
        body = {"server": target, "node": "pve", "storage": "local", "bridge": "vmbr1",
                "name": "web-2", "accepted_key": ssh.key_fingerprint(SSH_KEY)}  # fmt: skip
        url = f"{source}/vms/100/transfer"
        task = studio.finish(studio.http.post(url, json=body))
        assert task["state"] == "done", task
        assert [name for *_, name, _fmt in served] == ["local:100/a.qcow2", "local:100/efi.raw"]
        form = other.called("POST", ".*/qemu")[0]
        assert form["virtio0"].startswith("local:0,import-from=local:import/kvmstudio-")
        assert (form["cores"], form["sockets"], form["ostype"]) == ("2", "2", "win11")
        assert (form["net0"], form["boot"]) == ("e1000,bridge=vmbr1", "order=virtio0")
        assert "import-from" in form["efidisk0"]
        # Nothing is left behind: not here, not in the storage it went through.
        assert other.uploads == {}
        assert list(library.iterdir()) == []
        assert 100 in pve.vms
        pve.status[100] = "running"
        assert code(studio.http.post(url, json=body)) == "vm.not_shut_off"
    finally:
        other.close()


def test_an_expired_ticket_is_renewed_with_the_password(studio: Studio, pve: FakePve) -> None:
    """After a night asleep, the ticket is over and the clock here does not know."""
    base = studio.connect()
    pve.add(100)
    pve.age += 1
    assert len(studio.http.get(f"{base}/vms").json()) == 1
    # What was refused is asked again once, and done once.
    pve.age += 1
    assert studio.http.post(f"{base}/vms/100/power", json={"action": "start"}).status_code == 204
    assert pve.status[100] == "running"


def test_a_code_is_never_guessed_to_sign_in_again(studio: Studio, pve: FakePve) -> None:
    pve.otp = "123456"
    base = studio.connect(otp="123456")
    pve.age += 1
    assert code(studio.http.get(f"{base}/vms")) == "pve.signed_out"
    # The library shows the server as disconnected, to be signed in to again.
    assert [s["connected"] for s in studio.http.get("/api/pve/servers").json()] == [False]


def test_a_number_taken_meanwhile_is_not_an_error(
    studio: Studio, pve: FakePve, library: Path
) -> None:
    base = studio.connect()
    pve.add(100)
    pve.taken.add(101)
    body = {"uuid": _local_vm(studio, library), "node": "pve", "storage": "local", "name": "Web"}
    done = studio.finish(studio.http.post(f"{base}/upload", json=body))
    assert (done["state"], done["result"]["vmid"]) == ("done", 102)
    assert pve.uploads == {}


def test_what_a_cut_copy_left_goes_at_the_next_connection(studio: Studio, pve: FakePve) -> None:
    volume = "local:import/kvmstudio-0123456789ab-0.qcow2"
    pve.uploads[volume] = b"half"
    left = Leftovers("cut")
    left.add_sent(Sent("127.0.0.1", pve.port, "pve", volume))
    left.close()
    studio.connect()
    for _ in range(100):
        if not pve.uploads:
            break
        time.sleep(0.05)
    assert pve.uploads == {}


def test_a_vm_half_made_there_goes_at_the_next_connection(studio: Studio, pve: FakePve) -> None:
    ours, other = "01234567-89ab-cdef-0123-456789abcdef", "11234567-89ab-cdef-0123-456789abcdef"
    cut = {"description": follow.UNFINISHED}
    pve.add(100, name="half", smbios1=f"uuid={ours}", **cut)
    # Another one, and one the person has since made their own.
    pve.add(101, name="another", smbios1=f"uuid={other}", **cut)
    studio.connect()
    client = studio.http.app.state.pve_servers  # type: ignore[attr-defined]
    client = client.client(client.all()[0].id)
    left = Leftovers("cut")
    left.add_sent(Sent(client.host, client.port, "pve", f"vm:{ours}"))
    left.leave()
    assert transfer.clean(client) == [f"vm:{ours}"]
    assert set(pve.vms) == {101}
    left = Leftovers("cut")
    left.add_sent(Sent(client.host, client.port, "pve", f"vm:{other}"))
    left.leave()
    pve.vms[101]["description"] = "Mine"
    transfer.clean(client)
    assert set(pve.vms) == {101}


def test_a_container_is_driven_like_a_vm_and_nothing_more(studio: Studio, pve: FakePve) -> None:
    server = studio.connect()
    pve.add(100)
    pve.containers[105] = ("web", "running")
    pve.containers[106] = ("old", "stopped")
    base = f"{server}/vms"
    listed = {v["vmid"]: v for v in studio.http.get(base).json()}
    assert (listed[105]["container"], listed[105]["state"]) == (True, "running")
    assert (listed[100]["container"], listed[106]["state"]) == (False, "shutoff")

    for action, sent in (("shutdown", "shutdown"), ("poweroff", "stop")):
        done = studio.http.post(f"{base}/105/power", json={"action": action})
        assert done.status_code == 204, done.text
        assert pve.called("POST", f"/nodes/pve/lxc/105/status/{sent}")
    assert studio.http.post(f"{base}/105/terminal").status_code == 200
    # The memory of a container cannot be kept.
    taken = studio.http.post(f"{base}/105/snapshots", json={"name": "avant", "memory": True})
    assert taken.status_code == 202
    assert pve.called("POST", "/nodes/pve/lxc/105/snapshot") == [{"snapname": "avant"}]
    assert code(studio.http.delete(f"{base}/105")) == "vm.not_shut_off"
    assert studio.http.delete(f"{base}/106").status_code == 204

    refused = [
        studio.http.post(f"{base}/105/power", json={"action": "pause"}),
        studio.http.post(f"{base}/105/console"),
        studio.http.get(f"{base}/105"),
        studio.http.get(f"{base}/105/hardware"),
        studio.http.post(f"{base}/105/clone", json={"name": "x"}),
        studio.http.post(f"{base}/105/template"),
        studio.http.post(f"{base}/105/clipboard"),
        studio.http.post(f"{base}/105/files/fetch", json={"paths": ["/etc/x"], "folder": "/x"}),
        studio.http.post(f"{base}/105/download", json={"name": "x"}),
    ]
    assert [code(r) for r in refused] == ["pve.container"] * len(refused)


def test_a_vm_goes_to_another_node_while_it_runs(studio: Studio, pve: FakePve) -> None:
    server = studio.connect()
    pve.add(100, "running")
    pve.add(101)
    pve.containers[105] = ("web", "running")
    base = f"{server}/vms"
    assert not any(v["movable"] for v in studio.http.get(base).json())
    pve.other_node = "pve2"
    movable = {v["vmid"]: v["movable"] for v in studio.http.get(base).json()}
    assert movable == {100: True, 101: True, 105: False}

    pve.preconditions = {
        "running": 1,
        "local_disks": [{"volid": "local:100/d.qcow2", "size": 4096, "cdrom": 0}],
        "not_allowed_nodes": {"pve2": {"unavailable_storages": ["local"]}},
        "local_resources": [],
    }
    found = studio.http.get(f"{base}/100/migration").json()
    [target] = found["targets"]
    assert (target["node"], target["missing"]) == ("pve2", ["local"])
    assert [s["name"] for s in target["storages"]] == ["fast"]
    assert (found["local_size"], found["held_by"]) == (4096, [])

    pve.log = ["mirror-scsi0: transferred 2 MiB of 4 MiB (50.00%) in 1s"]
    done = studio.finish(
        studio.http.post(f"{base}/100/migrate", json={"node": "pve2", "storage": "fast"})
    )
    assert (done["state"], done["result"]) == ("done", {"node": "pve2", "name": "vm100"})
    assert (
        studio.finish(studio.http.post(f"{base}/101/migrate", json={"node": "pve2"}))["state"]
        == "done"
    )
    assert pve.called("POST", "/nodes/pve/qemu/100/migrate") == [
        {"target": "pve2", "with-local-disks": "1", "online": "1", "targetstorage": "fast"}
    ]
    assert pve.called("POST", "/nodes/pve/qemu/101/migrate") == [
        {"target": "pve2", "with-local-disks": "1"}
    ]


def test_what_keeps_a_vm_on_its_node_is_said(studio: Studio, pve: FakePve) -> None:
    server = studio.connect()
    pve.add(100, "running")
    pve.containers[105] = ("web", "running")
    pve.other_node = "pve2"
    pve.preconditions = {
        "local_disks": [{"volid": "local:iso/debian.iso", "cdrom": 1}],
        "local_resources": ["hostpci0"],
    }
    url = f"{server}/vms/100"
    assert studio.http.get(f"{url}/migration").json()["held_by"] == [
        "hostpci0",
        "local:iso/debian.iso",
    ]
    for body, expected in (
        ({"node": "pve"}, "pve.same_node"),
        ({"node": "pve2/../x"}, "pve.bad_value"),
        ({"node": "pve2", "storage": "a,b=c"}, "pve.bad_value"),
    ):
        assert code(studio.http.post(f"{url}/migrate", json=body)) == expected
    assert code(studio.http.post(f"{server}/vms/105/migrate", json={"node": "pve2"})) == (
        "pve.container"
    )
    assert pve.called("POST", ".*/migrate") == []
    # The server ends it badly: its reason comes through.
    pve.task_result = "migration aborted"
    ended = studio.finish(studio.http.post(f"{url}/migrate", json={"node": "pve2"}))
    assert (ended["error_code"], ended["error_detail"]) == ("pve.task_failed", "migration aborted")


def test_a_template_stays_one_both_ways(
    studio: Studio, pve: FakePve, library: Path, served: list[tuple[str, ...]]
) -> None:
    pve.add(100, name="base", ostype="l26", template=1, scsi0="local:100/a.qcow2,size=1G")
    base = studio.connect()
    body = {"name": "Base", "accepted_key": ssh.key_fingerprint(SSH_KEY)}
    task = studio.finish(studio.http.post(f"{base}/vms/100/download", json=body))
    assert task["state"] == "done", task
    (made,) = studio.backend.state.vms.values()
    assert (made.name, made.metadata["template"]) == ("Base", "yes")

    back = {"uuid": made.uuid, "node": "pve", "storage": "local", "bridge": None, "name": "back"}
    task = studio.finish(studio.http.post(f"{base}/upload", json=back))
    assert task["state"] == "done", task
    assert [v["name"] for v in pve.vms.values() if v.get("template")] == ["base", "back"]


def test_going_back_starts_a_vm_whose_memory_stayed_behind(studio: Studio, pve: FakePve) -> None:
    pve.add(100, name="web")
    note = follow.noted("before", ran=True)  # what a copy writes
    pve.snapshots = [
        {"name": "hot", "snaptime": 5, "description": note},
        {"name": "cold", "snaptime": 6, "description": "off"},
        {"name": "current"},
    ]
    url = f"{studio.connect()}/vms/100/snapshots"
    shown = {s["name"]: s for s in studio.http.get(url).json()}
    assert (shown["hot"]["description"], shown["hot"]["memory_left"]) == ("before", True)
    assert (shown["cold"]["description"], shown["cold"]["memory_left"]) == ("off", False)
    for name, form in (("hot", {"start": "1"}), ("cold", {})):
        studio.finish(studio.http.post(f"{url}/{name}/revert"))
        assert pve.called("POST", f"/nodes/pve/qemu/100/snapshot/{name}/rollback") == [form]
