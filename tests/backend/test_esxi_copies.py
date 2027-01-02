"""Copies of VMs from and to an ESXi server (F-119)."""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from kvmstudio.app import create_app
from kvmstudio.backend.common import qemu_img
from kvmstudio.backend.common.storage import Storage
from kvmstudio.backend.types import DiskRef, ForeignDisk
from kvmstudio.config import Config
from kvmstudio.errors import ApiException
from kvmstudio.esxi import client as esxi_client
from kvmstudio.esxi import devices, files, host, layers, transfer
from kvmstudio.pve import client as pve_client
from kvmstudio.pve import ssh
from kvmstudio.services import copies, patience
from kvmstudio.services.tasks import Cancelled, Task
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
    assert lab.esxi.files == {"Été/disk-0.vmdk": b"local disk"}  # and nothing on the way
    assert lab.esxi.folders == []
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


def test_a_disk_that_was_cut_is_sent_again(
    lab: Lab, library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(patience, "RETRY_S", 0.01)
    uuid = lab.local_vm(library)
    sent: list[str] = []
    real = esxi_client.EsxiClient.put

    def put(self: Any, datastore: str, path: str, file: Path, on_sent: Any) -> None:
        sent.append(path.rpartition("/")[2])
        if len(sent) == 1:
            lab.esxi.cuts.append(1)
        real(self, datastore, path, file, on_sent)

    monkeypatch.setattr(esxi_client.EsxiClient, "put", put)
    task = lab.finish(lab.http.post(f"{lab.base}/upload", json=there(uuid=uuid)))
    assert task["state"] == "done", (task["error_code"], task["error_detail"])
    # Under another name: the server keeps the first one locked.
    assert len(set(sent)) == 2
    assert lab.esxi.files == {"Été/disk-0.vmdk": b"local disk"}


def test_a_copy_without_the_room_is_refused_at_once(
    lab: Lab, library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    uuid = lab.local_vm(library)
    monkeypatch.setattr(copies, "_taken", lambda _path: 70 * 1024**3)
    monkeypatch.setattr(
        type(lab.backend.storage), "image_info", lambda *_: {"virtual-size": 80 * 1024**3}
    )
    refused = lab.http.post(f"{lab.base}/upload", json=there(uuid=uuid))
    assert code(refused) == "pve.no_space_there"
    monkeypatch.setattr(copies, "_taken", lambda _path: 50 * 1024**3)
    monkeypatch.setattr("shutil.disk_usage", lambda _: SimpleNamespace(free=1024**3))
    refused = lab.http.post(f"{lab.base}/upload", json=there(uuid=uuid))
    assert code(refused) == "pve.no_space"


def test_disks_wait_where_the_vms_are_kept(library: Path, tmp_path: Path) -> None:
    source = SimpleNamespace(used=0, passing=0)
    place = tmp_path / "chosen"
    place.mkdir()
    config = Config.model_validate({"storage": {"vm_default_location": str(place)}})
    assert copies.working_space(config, source) == place  # type: ignore[arg-type]
    root = place / "KVM-Studio" / "VM"
    root.mkdir(parents=True)
    assert copies.working_space(config, source) == root  # type: ignore[arg-type]


def test_a_failed_copy_leaves_nothing(lab: Lab, library: Path) -> None:
    uuid = lab.local_vm(library)
    for step in ("CopyVirtualDisk_Task", "MoveVirtualDisk_Task", "ReconfigVM_Task"):
        lab.esxi.faults[step] = "FileFault"
        task = lab.finish(lab.http.post(f"{lab.base}/upload", json=there(uuid=uuid)))
        assert (task["state"], task["error_code"]) == ("failed", "pve.refused"), step
        assert lab.esxi.vms == {}
        assert lab.esxi.folders == []
        assert not list(library.glob(".transfer-*"))


@pytest.mark.parametrize("whole", [True, False], ids=["one-file", "snapshots"])
def test_a_disk_read_goes_on_after_a_cut(
    lab: Lab, library: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, whole: bool
) -> None:
    monkeypatch.setattr(patience, "RETRY_S", 0.01)
    uuid = lab.local_vm(library)
    vmid = lab.finish(lab.http.post(f"{lab.base}/upload", json=there(uuid=uuid)))["result"]["vmid"]
    # A full disk of 1 MiB, as the server streams it and as it holds it.
    raw, stream = tmp_path / "a.raw", tmp_path / "a.vmdk"
    raw.write_bytes(os.urandom(1024 * 1024))
    qemu_img.convert_to_stream(raw, "raw", stream, lambda _p: None)
    lab.esxi.files = {"Été/disk-0.vmdk": stream.read_bytes()}
    if whole:
        lab.esxi.files["Été/disk-0-flat.vmdk"] = raw.read_bytes()
    else:
        monkeypatch.setattr(devices, "_data_file", lambda _disk: None)
    size = next(d for d in map(_capacity, lab.esxi.vms[vmid]["devices"]) if d is not None)
    size.text = "1024"
    lab.esxi.cuts = [800_000, 100_000] if whole else [800_000]
    given: list[tuple[str, bytes]] = []
    storage = lab.backend.storage

    def convert(disk: ForeignDisk, dest: Path, _tell: Any, _fmt: str = "qcow2") -> None:
        given.append((disk.format, disk.path.read_bytes()))
        dest.write_bytes(b"")

    monkeypatch.setattr(storage, "convert_foreign", convert)
    answer = lab.http.post(f"{lab.base}/vms/{vmid}/download", json={"name": "Back"})
    task = lab.finish(answer)
    assert task["state"] == "done", (task["error_code"], task["error_detail"])
    assert given == ([("raw", raw.read_bytes())] if whole else [("vmdk", stream.read_bytes())])
    assert lab.esxi.cuts == []
    assert [p.name for p in (library / "Back").iterdir()] == ["Back.qcow2"]


def _capacity(device: Any) -> Any:
    return device.find("capacityInKB")


def test_a_vm_comes_from_the_server_and_goes_to_another(
    lab: Lab, library: Path, tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    uuid = lab.local_vm(library, profile="windows10", vcpus=2, memory_mib=4096)
    sent = lab.finish(lab.http.post(f"{lab.base}/upload", json=there(uuid=uuid)))
    vmid = sent["result"]["vmid"]
    vm = f"{lab.base}/vms/{vmid}"

    body = {"name": "Back", "network": "default"}
    task = lab.finish(lab.http.post(f"{vm}/download", json=body))
    assert task["state"] == "done", (task["error_code"], task["error_detail"])
    assert (library / "Back" / "Back.qcow2").read_bytes() == b"local disk"
    assert [p.name for p in (library / "Back").iterdir()] == ["Back.qcow2"]
    back = lab.backend.state.vm(task["result"]["uuid"])
    assert (back.vcpus, back.memory_mib, back.profile) == (2, 4096, "windows10")

    lab.esxi.wrong_sum = True
    task = lab.finish(lab.http.post(f"{vm}/download", json={"name": "Damaged"}))
    assert (task["state"], task["error_code"]) == ("failed", "esxi.damaged")
    assert not (library / "Damaged").exists()
    lab.esxi.wrong_sum = False

    def no_ssh(address: str) -> str:
        raise ApiException(503, "pve.ssh_unreachable", address)

    monkeypatch.setattr(ssh, "host_key", no_ssh)
    pve = FakePve(tmp_path_factory.mktemp("pve-cert"))
    try:
        target = lab.connect("pve", pve.port, PVE_PASSWORD).rpartition("/")[2]
        body = {"server": target, "node": "pve", "storage": "local", "name": "web"}
        task = lab.finish(lab.http.post(f"{vm}/transfer", json=body))
        assert task["state"] == "done", (task["error_code"], task["error_detail"])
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
    uuid = lab.local_vm(library)
    vmid = lab.finish(lab.http.post(f"{lab.base}/upload", json=there(uuid=uuid)))["result"]["vmid"]
    real = esxi_client.EsxiClient.fetch

    def slow(*args: Any) -> Any:
        time.sleep(0.2)
        return real(*args)

    monkeypatch.setattr(esxi_client.EsxiClient, "fetch", slow)
    answer = lab.http.post(f"{lab.base}/vms/{vmid}/download", json={"name": "Back"})
    assert lab.finish(answer)["state"] == "done"
    assert lab.esxi.calls.count("HttpNfcLeaseProgress") > 1


def test_a_vm_left_half_made_goes_at_the_next_connection(lab: Lab) -> None:
    ours, other = (f"{n * 8}-0000-4000-8000-000000000000" for n in "ab")
    lab.esxi.add(1, "half")
    lab.esxi.add(2, "someone-else")
    lab.esxi.vms[1]["identifier"], lab.esxi.vms[2]["identifier"] = ours, other
    left = Leftovers("cut")
    left.add_sent(Sent("127.0.0.1", lab.esxi.port, "", f"vm:{ours}"))
    left.add_sent(Sent("127.0.0.1", lab.esxi.port, "", "dir:[ds 1] kvmstudio-0123456789ab"))
    left.add_sent(Sent("127.0.0.1", lab.esxi.port, "", "dir:[ds 1] someone"))
    lab.esxi.folders = ["kvmstudio-0123456789ab", "someone"]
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
    assert lab.esxi.folders == ["someone"]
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


def test_a_disk_goes_in_one_file(tmp_path: Path) -> None:
    """A server refuses one in several pieces, which is how QEMU cuts it past 2 GB."""
    raw, vmdk = tmp_path / "a.raw", tmp_path / "a.vmdk"
    with raw.open("wb") as file:
        file.truncate(3 << 30)
        file.seek(5 << 29)
        file.write(b"end")
    Storage().copy_with_progress(raw, "raw", vmdk, "vmdk", lambda _p: None)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.raw", "a.vmdk"]
    assert b'createType="monolithicSparse"' in vmdk.read_bytes()


def test_a_template_becomes_a_vm_where_there_are_none(lab: Lab, library: Path) -> None:
    uuid = lab.local_vm(library)
    lab.backend.vms.set_template(uuid, True)
    task = lab.finish(lab.http.post(f"{lab.base}/upload", json=there(uuid=uuid)))
    assert (task["state"], task["result"]["warnings"]) == ("done", ["template_not_there"]), task


def test_the_copy_an_esxi_server_makes_of_a_disk_shows_how_far_it_is(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = Task("pve_download", "web")
    heard: list[Any] = []

    def copy(_client: Any, _source: str, _dest: str, on_progress: Any) -> None:
        on_progress(0.25)
        heard.append((task.phase, task.done_bytes, task.total_bytes, task.speed))
        task.cancel.set()
        on_progress(0.5)

    monkeypatch.setattr(files, "copy_disk", copy)
    monkeypatch.setattr(files, "make_folder", lambda *_a: None)
    monkeypatch.setattr(files, "delete", lambda *_a: heard.append("deleted"))
    monkeypatch.setattr(host, "check_room", lambda *_a: None)
    client: Any = SimpleNamespace(host="h", port=443)
    disks = layers._Layers(client, FakeBackend(), SimpleNamespace(vmid=1), 800)  # type: ignore[arg-type]
    with pytest.raises(Cancelled), disks._copied("[ds] web/web.vmdk", 800, task):
        pass
    assert heard == [("snapshot", 200, 800, None), "deleted"]


def test_a_busy_server_has_time_to_make_the_folder_of_the_disks(
    lab: Lab, library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Seen for real: more than twenty seconds, and the copy failed before it began.
    given: list[float] = []
    real = esxi_client.EsxiClient._send

    def send(self: Any, method: str, target: Any, args: Any, timeout: float = 20.0) -> Any:
        if method == "MakeDirectory":
            given.append(timeout)
        return real(self, method, target, args, timeout)

    monkeypatch.setattr(esxi_client.EsxiClient, "_send", send)
    test_a_vm_goes_to_the_server(lab, library)
    assert min(given, default=0) >= 300
