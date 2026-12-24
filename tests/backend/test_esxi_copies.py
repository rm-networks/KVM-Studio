"""Copies of VMs from and to an ESXi server (F-119)."""

from __future__ import annotations

import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from kvmstudio.app import create_app
from kvmstudio.backend.common import qemu_img
from kvmstudio.backend.types import DiskRef
from kvmstudio.config import Config
from kvmstudio.esxi import client as esxi_client
from kvmstudio.esxi import transfer
from kvmstudio.pve import client as pve_client
from kvmstudio.services.unfinished import Leftovers, Sent

from .conftest import TOKEN
from .fake_backend import FakeBackend
from .fake_esxi import PASSWORD, FakeEsxi
from .fake_pve import PASSWORD as PVE_PASSWORD
from .fake_pve import FakePve

AUTH = {"Authorization": f"Bearer {TOKEN}"}


class Lab:
    def __init__(self, http: TestClient, backend: FakeBackend, esxi: FakeEsxi) -> None:
        self.http, self.backend, self.esxi = http, backend, esxi
        self.base = self.connect("esxi", esxi.port, PASSWORD)

    def connect(self, kind: str, port: int, password: str) -> str:
        url = f"/api/{kind}/servers"
        body = {"host": "127.0.0.1", "port": port, "username": "root", "password": password}
        shown = self.http.post(url, json=body).json()["error"]["detail"]
        answer = self.http.post(url, json={**body, "accepted_fingerprint": shown})
        assert answer.status_code == 201, answer.text
        return f"{url}/{answer.json()['id']}"

    def local_vm(self, library: Path, **values: Any) -> str:
        disk = library / "Web.qcow2"
        disk.write_bytes(b"local disk")
        ref = DiskRef("disk", "file", str(disk), "vda", False, (), "qcow2")
        return self.backend.state.add_vm("Web", disks=[ref], **values).uuid

    def finish(self, answer: Any) -> dict[str, Any]:
        assert answer.status_code == 202, answer.text
        for _ in range(500):
            task: dict[str, Any] = self.http.get(f"/api/tasks/{answer.json()['id']}").json()
            if task["state"] != "running":
                return task
            time.sleep(0.01)
        raise AssertionError("the task never ends")


@pytest.fixture(scope="module")
def certificate(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("copies-cert")


@pytest.fixture
def lab(
    lib_config: Config,
    frontend_dir: Path,
    tmp_path: Path,
    certificate: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Lab]:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(esxi_client, "_TASK_POLL", 0.01)
    monkeypatch.setattr(pve_client, "_TASK_POLL", 0.01)
    esxi, backend = FakeEsxi(certificate), FakeBackend()
    app = create_app(lib_config, backend, TOKEN, mode="web", frontend_dir=frontend_dir)
    yield Lab(TestClient(app, base_url="http://127.0.0.1", headers=AUTH), backend, esxi)
    esxi.close()


def code(answer: Any) -> str:
    return str(answer.json()["error"]["code"])


def there(**values: Any) -> dict[str, Any]:
    return {"node": "x", "storage": "ds 1", "bridge": "VM Network", "name": "Été", **values}


def test_a_vm_goes_to_the_server(lab: Lab, library: Path) -> None:
    uuid = lab.local_vm(library, profile="linux", vcpus=2, memory_mib=2048)
    task = lab.finish(lab.http.post(f"{lab.base}/upload", json=there(uuid=uuid)))
    assert (task["state"], task["result"]["name"]) == ("done", "Été"), task
    vm = lab.esxi.vms[task["result"]["vmid"]]
    assert (vm["name"], vm["cpus"], vm["memory"], vm["guest"]) == (
        "Été", 2, 2048, "other6xLinux64Guest",
    )  # fmt: skip
    assert list(lab.esxi.disks.values()) == [b"local disk"]
    assert [lease["state"] for lease in lab.esxi.leases.values()] == ["complete"]
    assert not list(library.glob(".transfer-*"))
    assert (library / "Web.qcow2").read_bytes() == b"local disk"

    assert code(lab.http.post(f"{lab.base}/upload", json=there(uuid=uuid))) == "vm.exists"
    for values, expected in (
        ({"name": "a/b"}, "esxi.bad_name"),
        ({"name": "b", "storage": "gone"}, "esxi.no_datastore"),
        ({"name": "b", "storage": "../x"}, "pve.bad_value"),
    ):
        answer = lab.http.post(f"{lab.base}/upload", json=there(uuid=uuid, **values))
        assert code(answer) == expected
    lab.backend.state.vm(uuid).state = "running"
    refused = lab.http.post(f"{lab.base}/upload", json=there(uuid=uuid, name="b"))
    assert code(refused) == "vm.not_shut_off"


def test_a_damaged_copy_is_removed(lab: Lab, library: Path) -> None:
    uuid = lab.local_vm(library)
    lab.esxi.wrong_sum = True
    task = lab.finish(lab.http.post(f"{lab.base}/upload", json=there(uuid=uuid)))
    assert (task["state"], task["error_code"]) == ("failed", "esxi.damaged")
    assert lab.esxi.vms == {}  # the lease was given up: the server removes the VM
    assert not list(library.glob(".transfer-*"))


def test_a_vm_comes_from_the_server_and_goes_to_another(
    lab: Lab, library: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    uuid = lab.local_vm(library, profile="windows10", vcpus=2, memory_mib=4096)
    sent = lab.finish(lab.http.post(f"{lab.base}/upload", json=there(uuid=uuid)))
    vmid = sent["result"]["vmid"]
    vm = f"{lab.base}/vms/{vmid}"

    body = {"name": "Back", "network": "default"}
    task = lab.finish(lab.http.post(f"{vm}/download", json=body))
    assert task["state"] == "done", task
    assert (library / "Back" / "Back.qcow2").read_bytes() == b"local disk"
    assert [p.name for p in (library / "Back").iterdir()] == ["Back.qcow2"]
    back = lab.backend.state.vm(task["result"]["uuid"])
    assert (back.vcpus, back.memory_mib, back.profile) == (2, 4096, "windows10")

    lab.esxi.wrong_sum = True
    task = lab.finish(lab.http.post(f"{vm}/download", json={"name": "Damaged"}))
    assert (task["state"], task["error_code"]) == ("failed", "esxi.damaged")
    assert not (library / "Damaged").exists()
    lab.esxi.wrong_sum = False

    pve = FakePve(tmp_path_factory.mktemp("pve-cert"))
    try:
        target = lab.connect("pve", pve.port, PVE_PASSWORD).rpartition("/")[2]
        body = {"server": target, "node": "pve", "storage": "local", "name": "web"}
        task = lab.finish(lab.http.post(f"{vm}/transfer", json=body))
        assert task["state"] == "done", task
        form = pve.called("POST", "/nodes/pve/qemu")[0]
        assert form["sata0"].startswith("local:0,import-from=local:import/kvmstudio-")
        assert (form["boot"], form["ostype"]) == ("order=sata0", "win10")
        assert pve.uploads == {}
    finally:
        pve.close()
    assert vmid in lab.esxi.vms
    lab.esxi.vms[vmid]["state"] = "poweredOn"
    assert code(lab.http.post(f"{vm}/download", json={"name": "b"})) == "vm.not_shut_off"


def test_a_lease_is_renewed_while_it_lasts(
    lab: Lab, library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(transfer, "RENEW_S", 0.01)
    storage = lab.backend.storage
    real = storage.copy_with_progress

    def slow(*args: Any) -> None:
        time.sleep(0.2)
        real(*args)

    monkeypatch.setattr(storage, "copy_with_progress", slow)
    uuid = lab.local_vm(library)
    assert lab.finish(lab.http.post(f"{lab.base}/upload", json=there(uuid=uuid)))["state"] == "done"
    assert lab.esxi.calls.count("HttpNfcLeaseProgress") > 1


def test_a_vm_left_half_made_goes_at_the_next_connection(lab: Lab) -> None:
    ours, other = (f"{n * 8}-0000-4000-8000-000000000000" for n in "ab")
    lab.esxi.add(1, "half")
    lab.esxi.add(2, "someone-else")
    lab.esxi.vms[1]["identifier"], lab.esxi.vms[2]["identifier"] = ours, other
    left = Leftovers("cut")
    left.add_sent(Sent("127.0.0.1", lab.esxi.port, "", f"vm:{ours}"))
    left.close()
    lab.http.post(
        "/api/esxi/servers",
        json={"host": "127.0.0.1", "port": lab.esxi.port, "username": "root", "password": PASSWORD},
    )
    for _ in range(200):
        if len(lab.esxi.vms) == 1 and not left.path.exists():
            break
        time.sleep(0.02)
    assert list(lab.esxi.vms) == [2]
    assert not left.path.exists()


def test_guest_systems_are_recognised() -> None:
    names = {
        "windows11_64Guest": "win11", "windows2019srvNext_64Guest": "win11",
        "windows9_64Guest": "win10", "windows7Guest": "win7", "winXPProGuest": "win7",
        "debian12_64Guest": "l26", "other6xLinux64Guest": "l26", "otherLinuxGuest": "l26",
        "otherGuest64": "other", "freebsd14_64Guest": "other",
    }  # fmt: skip
    assert {name: transfer._ostype(name) for name in names} == names


@pytest.mark.parametrize(
    "content", [b"", b"\xa5" * 70000, bytes(range(1, 256)) * 1200], ids=["empty", "same", "varied"]
)
def test_a_disk_stream_has_one_end(tmp_path: Path, content: bytes) -> None:
    """ESXi refuses a stream without its end, and stops at the first one."""
    raw, vmdk = tmp_path / "a.raw", tmp_path / "a.vmdk"
    raw.write_bytes(content.ljust(1024 * 1024, b"\0"))
    qemu_img.convert_to_stream(raw, "raw", vmdk, lambda _p: None)
    data = vmdk.read_bytes()
    assert len(data) % 512 == 0
    assert data[-512:] == bytes(512)
    if content:
        assert any(data[-1024:-512])
    compared = subprocess.run(  # noqa: S603
        ["qemu-img", "compare", "-f", "raw", "-F", "vmdk", str(raw), str(vmdk)],  # noqa: S607
        capture_output=True, check=False,
    )  # fmt: skip
    assert compared.returncode == 0
