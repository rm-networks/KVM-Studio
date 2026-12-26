"""ESXi servers, against a small one that speaks the same API."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from kvmstudio.app import create_app
from kvmstudio.config import Config
from kvmstudio.esxi import client as esxi_client

from .conftest import TOKEN
from .fake_backend import FakeBackend
from .fake_esxi import PASSWORD, FakeEsxi

AUTH = {"Authorization": f"Bearer {TOKEN}"}
SERVERS = "/api/esxi/servers"
NEW = {
    "node": "x",
    "name": "Été & co",
    "ostype": "l26",
    "memory_mib": 2048,
    "cores": 2,
    "sockets": 2,
    "storage": "ds 1",
    "disk_gib": 8,
    "bus": "scsi",
    "bridge": "VM Network",
    "nic_model": "vmxnet3",
    "iso": "[ds 1] ISO/debian.iso",
}


@pytest.fixture(scope="module")
def certificate(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("esxi-cert")


@pytest.fixture
def esxi(tmp_path: Path, certificate: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeEsxi]:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(esxi_client, "_TASK_POLL", 0.01)
    fake = FakeEsxi(certificate)
    yield fake
    fake.close()


@pytest.fixture
def http(config: Config, frontend_dir: Path, esxi: FakeEsxi) -> TestClient:
    app = create_app(config, FakeBackend(), TOKEN, mode="web", frontend_dir=frontend_dir)
    return TestClient(app, base_url="http://127.0.0.1", headers=AUTH)


def sign_in(http: TestClient, esxi: FakeEsxi, **values: Any) -> Any:
    body = {"host": "127.0.0.1", "port": esxi.port, "username": "root", "password": PASSWORD}
    return http.post(SERVERS, json={**body, **values})


@pytest.fixture
def server(http: TestClient, esxi: FakeEsxi) -> str:
    shown = sign_in(http, esxi).json()["error"]["detail"]
    assert esxi.calls == []  # the password waits for the certificate to be accepted
    answer = sign_in(http, esxi, accepted_fingerprint=shown)
    assert answer.status_code == 201, answer.text
    return f"{SERVERS}/{answer.json()['id']}"


def code(answer: Any) -> str:
    return str(answer.json()["error"]["code"])


def finish(http: TestClient, answer: Any) -> dict[str, Any]:
    assert answer.status_code == 202, answer.text
    for _ in range(500):
        task: dict[str, Any] = http.get(f"/api/tasks/{answer.json()['id']}").json()
        if task["state"] != "running":
            return task
        time.sleep(0.01)
    raise AssertionError("the task does not end")


def test_signing_in(http: TestClient, esxi: FakeEsxi, server: str, tmp_path: Path) -> None:
    shown = sign_in(http, esxi, password="wrong")
    assert code(shown) == "pve.login_failed"
    saved = next((tmp_path / "config").rglob("esxi.json"))
    assert "secret" not in saved.read_text()
    assert server.rpartition("/")[2].startswith("esxi-")
    # Kept apart from the servers of the other kind.
    assert http.get("/api/pve/servers").json() == []
    esxi.api_type = "VirtualCenter"
    assert code(sign_in(http, esxi)) == "esxi.not_a_host"
    assert http.post(f"{server}/disconnect").status_code == 204
    assert code(http.get(f"{server}/vms")) == "pve.signed_out"
    assert http.delete(server).status_code == 204
    assert http.get(SERVERS).json() == []


def test_a_session_the_server_ended_is_opened_again(
    http: TestClient, esxi: FakeEsxi, server: str
) -> None:
    esxi.add(1, "web")
    esxi.sessions.clear()
    assert [v["name"] for v in http.get(f"{server}/vms").json()] == ["web"]
    esxi.sessions.clear()
    assert http.post(f"{server}/networks", json={"name": "Lab"}).status_code == 204
    # A server without VMs is not taken for an ended session.
    esxi.vms.clear()
    logins = esxi.calls.count("Login")
    assert http.get(f"{server}/vms").json() == []
    assert esxi.calls.count("Login") == logins


def test_the_server_page(http: TestClient, esxi: FakeEsxi, server: str) -> None:
    usage = http.get(f"{server}/nodes/x/usage").json()
    assert (usage["version"], usage["cpu_percent"], usage["cpus"]) == ("9.0.0", 25.0, 8)
    assert usage["storages"][0]["used"] == 40 * 1024**3
    found = http.get(f"{server}/nodes/x").json()
    # The network of the server itself is not for VMs.
    assert found["bridges"] == ["VM Network"]


def test_what_happened_on_the_server(http: TestClient, esxi: FakeEsxi, server: str) -> None:
    esxi.add(1, "web")
    assert http.delete(f"{server}/vms/1").status_code == 204
    (task,) = http.get(f"{server}/nodes/x/tasks").json()
    assert (task["kind"], task["target"], task["user"]) == ("Rename", "web", "root")
    assert (task["ended"] - task["started"], task["status"]) == (2, "OK")
    esxi.progress = 42
    (task,) = http.get(f"{server}/nodes/x/tasks").json()
    assert (task["ended"], task["progress"]) == (None, 0.42)
    esxi.progress = None
    # The latest first, without what the server says to itself.
    log = http.get(f"{server}/nodes/x/log").json()
    assert [(e["target"], e["text"]) for e in log] == [
        ("", "User root logged in"),
        ("web", "web is powered on"),
    ]
    assert not esxi.collectors  # nothing is left open there


def test_creating_changing_and_deleting(http: TestClient, esxi: FakeEsxi, server: str) -> None:
    made = http.post(f"{server}/vms", json=NEW)
    assert made.status_code == 201, made.text
    assert (made.json()["name"], made.json()["vcpus"]) == ("Été & co", 4)
    vm = f"{server}/vms/{made.json()['vmid']}"

    def hardware() -> dict[str, Any]:
        found: dict[str, Any] = http.get(f"{vm}/hardware").json()
        return found

    now = hardware()
    assert [(d["key"], d["kind"], d["size"]) for d in now["drives"]] == [
        ("scsi0:0", "disk", "8G"),
        ("sata0:0", "cdrom", ""),
    ]
    assert (now["sockets"], now["cores"], len(now["nics"])) == (2, 2, 1)
    nic = now["nics"][0]["key"]

    disk = {"digest": now["digest"], "bus": "scsi", "storage": "ds 1", "size_gib": 4}
    assert http.post(f"{vm}/disks", json=disk).json() == {"key": "scsi0:1"}
    # Decided on what is no longer there.
    assert code(http.post(f"{vm}/disks", json=disk)) == "esxi.changed"
    disk["digest"] = hardware()["digest"]
    assert code(http.post(f"{vm}/disks", json={**disk, "bus": "virtio"})) == "pve.bad_value"
    size = {"digest": disk["digest"], "size_gib": 2}
    assert code(http.put(f"{vm}/disks/scsi0:1/size", json=size)) == "esxi.only_grow"
    assert http.put(f"{vm}/disks/scsi0:1/size", json={**size, "size_gib": 5}).status_code == 204
    assert [d["size"] for d in hardware()["drives"]] == ["8G", "", "5G"]

    media = {"digest": hardware()["digest"], "volume": "[ds 1] ../../etc/x.iso"}
    assert code(http.put(f"{vm}/cdroms/sata0:0", json=media)) == "pve.bad_value"
    assert http.put(f"{vm}/cdroms/sata0:0", json={**media, "volume": None}).status_code == 204
    assert hardware()["drives"][1]["volume"] == ""

    card = {"digest": hardware()["digest"], "model": "vmxnet3", "bridge": "Lab", "connected": False}
    assert http.put(f"{vm}/nics/{nic}", json=card).status_code == 204
    assert (hardware()["nics"][0]["bridge"], hardware()["nics"][0]["connected"]) == ("Lab", False)
    card["digest"] = hardware()["digest"]
    assert code(http.put(f"{vm}/nics/{nic}", json={**card, "model": "e1000"})) == "esxi.nic_model"
    query = {"digest": hardware()["digest"]}
    assert http.delete(f"{vm}/nics/{nic}", params=query).status_code == 204

    for erase, said in ((False, None), (True, "destroy")):
        key = hardware()["drives"][-1]["key"]
        query = {"digest": hardware()["digest"], "erase": str(erase)}
        assert http.delete(f"{vm}/drives/{key}", params=query).status_code == 204
        assert next(iter(esxi.vms.values()))["erased"] == said
        if not erase:
            http.post(f"{vm}/disks", json={**disk, "digest": hardware()["digest"]})

    options = {"digest": hardware()["digest"], "name": "web", "cores": 1, "notes": "n"}
    assert http.put(vm, json=options).status_code == 204
    assert (hardware()["sockets"], hardware()["cores"], hardware()["notes"]) == (2, 1, "n")
    bad = {"digest": hardware()["digest"], "name": "a/b"}
    assert code(http.put(vm, json=bad)) == "esxi.bad_name"

    assert http.post(f"{vm}/power", json={"action": "start"}).status_code == 204
    assert code(http.delete(vm)) == "vm.not_shut_off"
    assert code(http.post(f"{vm}/power", json={"action": "pause"})) == "esxi.no_pause"
    http.post(f"{vm}/power", json={"action": "poweroff"})
    assert http.delete(vm).status_code == 204
    assert esxi.vms == {}


def test_a_free_licence_is_said(http: TestClient, esxi: FakeEsxi, server: str) -> None:
    esxi.add(1, "web")
    esxi.faults["PowerOnVM_Task"] = "RestrictedVersion"
    assert code(http.post(f"{server}/vms/1/power", json={"action": "start"})) == "esxi.licence"


def test_snapshots(http: TestClient, esxi: FakeEsxi, server: str) -> None:
    esxi.add(1, "web")
    url = f"{server}/vms/1/snapshots"
    assert http.get(url).json() == []
    assert finish(http, http.post(url, json={"name": "before"}))["state"] == "done"
    assert finish(http, http.post(url, json={"name": "before"}))["error_code"] == "snapshot.exists"
    found = http.get(url).json()
    assert [(s["name"], s["current"], s["created"] > 0) for s in found] == [("before", True, True)]
    assert finish(http, http.post(f"{url}/before/revert"))["state"] == "done"
    assert finish(http, http.delete(f"{url}/gone"))["error_code"] == "esxi.no_snapshot"
    assert finish(http, http.delete(f"{url}/before"))["state"] == "done"
    assert http.get(url).json() == []


def test_networks(http: TestClient, esxi: FakeEsxi, server: str) -> None:
    url = f"{server}/networks"
    assert http.post(url, json={"name": "Lab"}).status_code == 204
    assert http.post(url, json={"name": "Web", "switch": "vSwitch0", "vlan": 12}).status_code == 204
    assert code(http.post(url, json={"name": "Web"})) == "esxi.network_exists"
    found = {n["name"]: (n["switch"], n["vlan"], n["uplinks"]) for n in http.get(url).json()}
    assert found["Lab"] == ("vSwitch1", 0, [])
    assert found["Web"] == ("vSwitch0", 12, ["vmnic0"])
    assert http.put(f"{url}/Web", json={"vlan": 13}).status_code == 204
    # The way in: changing it could cut the server off.
    for refused in (
        http.put(f"{url}/Management Network", json={"vlan": 5}),
        http.delete(f"{url}/Management Network"),
    ):
        assert code(refused) == "esxi.management_network"
    for name in ("Lab", "Web"):
        assert http.delete(f"{url}/{name}").status_code == 204
    # The switch made for Lab goes with it, the one of the server stays.
    assert esxi.switches == ["vSwitch0"]


def test_images(http: TestClient, esxi: FakeEsxi, server: str, tmp_path: Path) -> None:
    image = tmp_path / "debian 13.iso"
    image.write_bytes(b"iso" * 1000)
    url = f"{server}/nodes/x/images"
    body = {"storage": "ds 1", "path": str(image)}
    assert finish(http, http.post(url, json=body))["state"] == "done"
    assert esxi.files == {"ISO/debian_13.iso": image.read_bytes()}
    volume = http.get(url).json()[0]["volume"]
    assert volume == "[ds 1] ISO/debian_13.iso"
    assert code(http.post(url, json=body)) == "esxi.image_exists"
    assert code(http.delete(url, params={"volume": "[ds 1] web/web.vmdk"})) == "pve.bad_value"
    other = tmp_path / "drivers.zip"
    other.write_bytes(b"zip")
    assert finish(http, http.post(url, json=body | {"path": str(other)}))["state"] == "done"
    assert [(i["name"], i["content"]) for i in http.get(url).json()] == [
        ("debian_13.iso", "iso"),
        ("drivers.zip", "file"),
    ]
    assert code(http.post(url, json=body | {"path": str(tmp_path)})) == "esxi.bad_file"
    for wrong in ("[ds 1] ISO/../web/web.vmdk", "[ds 1] ISO/a/b.vmdk", "[ds 1] ISO/..", "ISO/a"):
        assert code(http.delete(url, params={"volume": wrong})) == "pve.bad_value"
    for sent in (volume, "[ds 1] ISO/drivers.zip"):
        assert http.delete(url, params={"volume": sent}).status_code == 204
    assert esxi.files == {}


def test_a_document_type_is_refused() -> None:
    from kvmstudio.errors import ApiException

    with pytest.raises(ApiException) as exc:
        esxi_client._parse(b'<!DOCTYPE a [<!ENTITY b "c">]><a>&b;</a>')
    assert exc.value.code == "pve.bad_answer"
