"""The network lab designer: its picture, its check, labs as files (F-135, F-136)."""

from __future__ import annotations

import json
import time
import urllib.error
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from kvmstudio.backend.errors import Failed
from kvmstudio.backend.types import Reservation
from kvmstudio.errors import ApiException
from kvmstudio.services import lab_catalogue, lab_map

from .answers import code
from .test_labs import Lab

LABS = Path(__file__).parents[2] / "labs"


@pytest.fixture
def lab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Lab:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    return Lab(tmp_path)


def network(lab: Lab, name: str, subnet: str = "10.10.1.0/24", **more: Any) -> None:
    start = subnet.rsplit(".", 1)[0]
    dhcp = {"start": f"{start}.100", "end": f"{start}.200"}
    body = {"name": name, "kind": "host_only", "subnet": subnet, "dhcp": dhcp, **more}
    assert lab.http.post("/api/networks", json=body).status_code == 201


def plug(lab: Lab, uuid: str, name: str, vlans: list[int] | None = None) -> str:
    made = lab.http.post(f"/api/vms/{uuid}/nics", json={"network": name}).json()
    if vlans:
        lab.http.patch(f"/api/vms/{uuid}/nics/{made['mac']}", json={"vlans": vlans})
    return str(made["mac"])


def codes(lab: Lab, folder: str = "") -> dict[str, tuple[str, str, str]]:
    found = lab.http.get("/api/labs/check", params={"folder": folder}).json()
    return {f["code"]: (f["status"], f["about"], f["detail"]) for f in found}


def finished(lab: Lab, answer: Any) -> dict[str, Any]:
    assert answer.status_code == 202, answer.text
    for _ in range(500):
        task: dict[str, Any] = lab.http.get(f"/api/tasks/{answer.json()['id']}").json()
        if task["state"] != "running":
            return task
        time.sleep(0.01)
    raise AssertionError("never ends")


def small(**more: Any) -> dict[str, Any]:
    return {
        "title": "Two sites",
        "networks": [
            {
                "name": "lan",
                "kind": "host_only",
                "subnet": "10.20.0.0/24",
                "dhcp": {"start": "10.20.0.100", "end": "10.20.0.200"},
                "vlans": True,
                "x": 300,
                "y": 40,
            }
        ],
        "vms": [
            {"name": "router", "profile": "firewall", "memory_mib": 512, "vcpus": 1, "disk_gib": 4,
             "nics": [{"network": "lan", "vlans": [10, 20]}], "rank": 1, "role": "Routes.",
             "x": 20, "y": 40},
            {"name": "web", "profile": "linux", "memory_mib": 512, "vcpus": 1, "disk_gib": 4,
             "nics": [{"network": "lan", "vlans": [10]}]},
        ],
        "scripts": [{"name": "Hello", "language": "sh", "body": "echo hello"}],
        **more,
    }  # fmt: skip


def test_the_picture_of_a_folder(lab: Lab) -> None:
    network(lab, "lan", vlans=True)
    inside, _outside = lab.add("Site", "web"), lab.add("Other", "alone")
    mac = plug(lab, inside, "lan", [10])
    lab.backend.state.leases["lan"] = {mac.lower(): "10.10.1.100"}
    found = lab.http.get("/api/labs/map", params={"folder": "Site"}).json()
    assert [n["name"] for n in found["networks"]].count("lan") == 1
    (vm,) = found["vms"]
    (nic,) = vm["nics"]
    assert (vm["name"], nic["network"], nic["vlans"]) == ("web", "lan", [10])
    assert nic["address"] == "10.10.1.100"

    at = {"n:lan": {"x": 5, "y": 6}, f"v:{inside}": {"x": 7, "y": 8}, "v:gone": {"x": 1, "y": 1}}
    assert lab.http.put("/api/labs/layout", json={"places": at}).status_code == 204
    kept = lab.http.get("/api/labs/map").json()["places"]
    assert kept == {"n:lan": {"x": 5, "y": 6}, f"v:{inside}": {"x": 7, "y": 8}}
    far = {"n:lan": {"x": -5, "y": 6}}
    assert lab.http.put("/api/labs/layout", json={"places": far}).status_code == 422


def test_a_broken_layout_file_is_no_layout(lab: Lab) -> None:
    path = lab_map._path()
    path.parent.mkdir(parents=True)
    for text in ("[1]", "{", '{"n:lan": 3}', '{"n:lan": ["a", 1]}', "null"):
        path.write_text(text, encoding="utf-8")
        assert lab_map.layout() == {}


def test_what_does_not_hold_together(lab: Lab) -> None:
    network(lab, "lan", vlans=True)
    a, b = lab.add("Site", "a"), lab.add("Site", "b")
    plug(lab, a, "lan", [10])
    assert codes(lab, "Site")["vm_alone"] == ("info", "b", "")
    assert codes(lab, "Site")["vlan_alone"] == ("warn", "lan", "10")
    plug(lab, b, "lan", [10])
    assert codes(lab, "Site") == {"vlan_closed": ("info", "lan", "10")}
    router = lab.add("Site", "router")
    plug(lab, router, "lan", [10, 20])
    c = lab.add("Site", "c")
    mac = plug(lab, c, "lan", [20])
    assert codes(lab, "Site") == {"fine": ("ok", "", "")}

    # The same address twice, a stopped network, VLANs that are not kept apart.
    nics = lab.backend.state.vm(a).nics
    nics[0] = replace(nics[0], mac=mac)
    state = lab.backend.state.networks["lan"]
    state.info = replace(state.info, active=False, vlans=False)
    found = lab.http.get("/api/labs/check", params={"folder": "Site"}).json()
    assert found[0]["status"] == "fail"
    got = {f["code"]: f for f in found}
    assert got["same_mac"]["detail"] == f"a, c: {mac}"
    assert got["vlan_ignored"]["status"] == "fail"
    assert got["net_off"]["status"] == "warn"

    # Two networks with the same addresses.
    network(lab, "twin", "10.10.1.0/24")
    assert codes(lab)["overlap"] == ("fail", "lan, twin", "10.10.1.0/24, 10.10.1.0/24")


def test_a_lab_goes_out_and_comes_back(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    network(lab, "lan", vlans=True)
    web = lab.add("Site", "web")
    mac = plug(lab, web, "lan", [10])
    kept = {"lan": [Reservation(mac, "10.10.1.10", "web")]}
    networks = lab.backend.networks
    monkeypatch.setattr(networks, "reservations", lambda name: kept.setdefault(name, []))
    monkeypatch.setattr(networks, "set_reservations", kept.__setitem__)
    able = replace(lab.backend.capabilities, dhcp_reservations=True)
    monkeypatch.setattr(lab.backend, "capabilities", able)
    lab.http.put("/api/labs/places", json={"vms": [{"uuid": web, "rank": 2, "pause": 5}]})
    lab.backend.state.vm(web).notes = "the password is there"

    file = lab.http.get("/api/labs/file", params={"folder": "Site", "title": "Mine"}).json()
    text = json.dumps(file)
    assert not any(secret in text for secret in (mac, "password", web))
    assert file["vms"][0]["nics"][0]["address"] == "10.10.1.10"

    plan = lab.http.post("/api/labs/plan", json=file).json()
    assert plan["networks"] == [{"name": "lan", "action": "reuse", "here": "lan", "detail": ""}]
    assert plan["vms"] == [{"name": "web", "here": "web-2"}]
    task = finished(lab, lab.http.post("/api/labs/import", json={"lab": file, "folder": "Again"}))
    assert task["state"] == "done", task
    (uuid,) = task["result"]["vms"]
    made = lab.backend.state.vm(uuid)
    assert (made.name, made.nics[0].network, made.nics[0].vlans) == ("web-2", "lan", (10,))
    # The address belongs to the first one: it stays with it.
    assert [r.mac for r in kept["lan"]] == [mac]
    (row,) = lab.http.get("/api/labs", params={"folder": "Again"}).json()
    assert (row["rank"], row["pause"]) == (2, 5)


def test_a_lab_is_built_from_its_file(lab: Lab) -> None:
    task = finished(lab, lab.http.post("/api/labs/import", json={"lab": small(), "folder": "New"}))
    assert task["state"] == "done", task
    assert task["result"]["networks"] == ["lan"]
    assert (lab.root / "New").is_dir()
    found = lab.http.get("/api/labs/map", params={"folder": "New"}).json()
    assert {v["name"]: v["nics"][0]["vlans"] for v in found["vms"]} == {
        "router": [10, 20],
        "web": [10],
    }
    assert found["places"]["n:lan"] == {"x": 300, "y": 40}
    assert [s["name"] for s in lab.http.get("/api/scripts").json()] == ["Hello"]
    assert codes(lab, "New") == {"vlan_alone": ("warn", "lan", "20")}


def test_a_failed_import_leaves_nothing(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    before = {n.name for n in lab.backend.networks.all()}
    real = lab.backend.creation.create

    def create(config: Any, vm: Any) -> str:
        if vm.name == "web":
            raise Failed("vm.disk_failed", "no space left")
        return real(config, vm)

    monkeypatch.setattr(lab.backend.creation, "create", create)
    body = {"lab": small(), "folder": "New"}
    task = finished(lab, lab.http.post("/api/labs/import", json=body))
    assert (task["state"], task["error_code"]) == ("failed", "vm.disk_failed")
    assert not (lab.root / "New").exists()
    assert {n.name for n in lab.backend.networks.all()} == before
    assert lab.backend.vms.summaries() == []
    assert lab.http.get("/api/scripts").json() == []


def test_a_network_with_fewer_addresses_is_still_the_same(lab: Lab) -> None:
    """Windows shortens the range of the DHCP server: the lab is imported twice all the same."""
    file = small()
    file["networks"][0]["vlans"] = False
    for vm in file["vms"]:
        vm["nics"][0].pop("vlans")
    network(lab, "lan", "10.20.0.0/24", dhcp={"start": "10.20.0.100", "end": "10.20.0.115"})
    plan = lab.http.post("/api/labs/plan", json=file).json()
    assert plan["networks"][0]["action"] == "reuse"


def test_addresses_already_taken_are_said_before(lab: Lab) -> None:
    network(lab, "office", "10.20.0.0/16", dhcp=None)
    plan = lab.http.post("/api/labs/plan", json=small()).json()
    assert plan["networks"][0] == {
        "name": "lan",
        "action": "subnet",
        "here": "lan",
        "detail": "office",
    }
    refused = lab.http.post("/api/labs/import", json={"lab": small()})
    assert code(refused) == "lab.subnet_taken"
    other = {"lab": small(), "networks": {"lan": "nowhere"}}
    assert code(lab.http.post("/api/labs/import", json=other)) == "libvirt.no_network"


def test_an_image_comes_from_a_library(lab: Lab) -> None:
    body: dict[str, Any] = {"lab": small(), "images": {"web": "/etc/passwd"}}
    assert lab.http.post("/api/labs/import", json=body).status_code in (403, 404, 422)
    body = {"lab": small(), "unattended": ["web"]}
    assert code(lab.http.post("/api/labs/import", json=body)) == "easy.unknown_media"
    assert lab.backend.vms.summaries() == []


@pytest.mark.parametrize(
    "change",
    [
        {"title": ""},
        {"surprise": 1},
        {"version": 2},
        {"vms": [{"name": "../x", "profile": "linux", "memory_mib": 512, "vcpus": 1,
                  "disk_gib": 1}]},
        {"vms": [{"name": "a", "profile": "nothing", "memory_mib": 512, "vcpus": 1,
                  "disk_gib": 1}]},
        {"vms": [{"name": "a", "profile": "linux", "memory_mib": 512, "vcpus": 1, "disk_gib": 1,
                  "nics": [{"network": "missing"}]}]},
        {"vms": [{"name": "a", "profile": "linux", "memory_mib": 512, "vcpus": 1, "disk_gib": 1,
                  "nics": [{"network": "lan", "address": "192.0.2.1"}]}]},
        {"vms": [{"name": "a", "profile": "linux", "memory_mib": 512, "vcpus": 1, "disk_gib": 1,
                  "nics": [{"network": "lan", "vlans": [5000]}]}]},
        {"vms": [{"name": "a", "profile": "linux", "memory_mib": 512, "vcpus": 1, "disk_gib": 1,
                  "image": "file:///etc/passwd"}]},
        {"networks": [{"name": "lan", "kind": "nat", "subnet": "10.0.0.0/24",
                       "host_ip": "10.0.1.1"}]},
        {"networks": [{"name": "lan;rm", "kind": "nat", "subnet": "10.0.0.0/24"}]},
        {"networks": [{"name": "lan", "kind": "nat", "subnet": "nonsense"}]},
    ],
)  # fmt: skip
def test_a_bad_file_is_refused(lab: Lab, change: dict[str, Any]) -> None:
    refused = lab.http.post("/api/labs/plan", json=small(**change))
    assert (refused.status_code, code(refused)) == (422, "lab.bad_file")
    assert lab.http.post("/api/labs/import", json={"lab": small(**change)}).status_code == 422


def test_the_library_of_the_community() -> None:
    row = {"id": "a-lab", "title": "A lab"}
    answers = {"index.json": json.dumps({"labs": [row]}).encode()}

    def get(url: str, most: int) -> bytes:
        name = url.removeprefix(lab_catalogue.BASE + "/")
        if name not in answers:
            raise urllib.error.HTTPError(url, 404, "no", None, None)  # type: ignore[arg-type]
        return answers[name]

    assert [found.id for found in lab_catalogue.catalogue(get).labs] == ["a-lab"]
    with pytest.raises(ApiException, match="a-lab"):
        lab_catalogue.lab("a-lab", get)
    with pytest.raises(ApiException):
        lab_catalogue.lab("../../secret", get)
    answers["index.json"] = b'{"labs": [{"id": "../x", "title": "x"}]}'
    with pytest.raises(ApiException) as raised:
        lab_catalogue.catalogue(get)
    assert raised.value.code == "lab.library_silent"

    def cut(url: str, most: int) -> bytes:
        raise TimeoutError("no answer")

    with pytest.raises(ApiException) as raised:
        lab_catalogue.catalogue(cut)
    assert raised.value.code == "lab.library_silent"


def test_every_shared_lab_is_sound() -> None:
    """What a proposal to the library is checked against."""
    found = {
        path.stem: lab_catalogue.parse(path.read_bytes())
        for path in LABS.glob("*.json")
        if path.stem != "index"
    }
    assert found
    for lab_id, shared in found.items():
        assert lab_catalogue.ID.match(lab_id), lab_id
        assert shared.fr is not None, lab_id
        for texts in (shared, shared.fr):
            assert all((texts.title, texts.summary, texts.description)), lab_id
        assert shared.author, lab_id
        joined = {nic.network for vm in shared.vms for nic in vm.nics}
        assert joined == {n.name for n in shared.networks}, lab_id
    index = (LABS / "index.json").read_text(encoding="utf-8")
    assert index == lab_catalogue.index(found), "run labs/index.py"


def test_a_lab_starts_its_networks_first(lab: Lab) -> None:
    network(lab, "lan")
    network(lab, "elsewhere", "10.10.2.0/24")
    plug(lab, lab.add("Site", "web"), "lan")
    for name in ("lan", "elsewhere"):
        lab.http.patch(f"/api/networks/{name}", json={"active": False})
    assert lab.run("start", "Site")["result"]["started"] == ["web"]
    on = {n["name"]: n["active"] for n in lab.http.get("/api/networks").json()}
    assert (on["lan"], on["elsewhere"]) == (True, False)


def test_an_export_can_always_be_imported(lab: Lab) -> None:
    """Names, tags and addresses libvirt takes, and a lab file does not."""
    network(lab, "lan")
    state = lab.backend.state
    info = replace(state.networks["lan"].info, name="réseau 1", bridge="kvmnet77")
    state.networks[info.name] = replace(state.networks["lan"], info=info)
    first, second = lab.add("Site", "poste-1"), lab.add("Site", "poste-2")
    plug(lab, first, "lan")
    plug(lab, second, info.name)
    state.vm(first).name, state.vm(second).name = "\u00e9t\u00e9", "\u00e0t\u00e8"
    file = lab.http.get("/api/labs/file", params={"folder": "Site", "title": "Mine"})
    assert file.status_code == 200, file.text
    body = file.json()
    assert len({vm["name"] for vm in body["vms"]}) == 2
    names = {n["name"] for n in body["networks"]}
    assert {nic["network"] for vm in body["vms"] for nic in vm["nics"]} == names
    assert lab.http.post("/api/labs/plan", json=body).status_code == 200


def test_texts_and_addresses_of_a_file(lab: Lab) -> None:
    def said(body: dict[str, Any]) -> str:
        answer = lab.http.post("/api/labs/plan", json=body)
        assert answer.status_code == 422, answer.text
        return str(answer.json()["error"]["detail"])

    body = small()
    body["vms"][0]["role"] = "a\u0001b"
    assert "role" in said(body)
    body = small()
    for vm in body["vms"]:
        vm["nics"][0]["address"] = "10.20.0.7"
    assert "twice" in said(body)
    body = small(description="Line one.\nLine two.\tEnd.")
    assert lab.http.post("/api/labs/plan", json=body).status_code == 200


def test_vlans_that_this_computer_does_not_have(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    file = small()
    file["networks"][0]["vlans"] = True
    file["vms"][0]["nics"][0]["vlans"] = [10]
    network(lab, "plain", "10.77.0.0/24", dhcp=None)
    chosen = {"lab": file, "networks": {"lan": "plain"}}
    assert code(lab.http.post("/api/labs/import", json=chosen)) == "net.no_vlans"

    old = replace(lab.backend.host.info(), vlans=False)
    monkeypatch.setattr(lab.backend.host, "info", lambda: old)
    assert lab.http.get("/api/info").json()["features"]["vlans"] is False
    plan = lab.http.post("/api/labs/plan", json=file).json()
    assert plan["networks"][0]["action"] == "not_here"
    assert code(lab.http.post("/api/labs/import", json={"lab": file})) == "lab.not_here"
