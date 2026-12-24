"""Folders started and stopped as labs."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from kvmstudio.app import create_app
from kvmstudio.config import Config, StorageSettings
from kvmstudio.services import labs

from .fake_backend import FakeBackend
from .test_pve import code


class Lab:
    def __init__(self, tmp_path: Path) -> None:
        self.backend = FakeBackend()
        self.root = tmp_path / "KVM-Studio" / "VM"
        self.root.mkdir(parents=True)
        config = Config(storage=StorageSettings(vm_default_location=tmp_path))
        app = create_app(config, self.backend, "t", mode="web")
        headers = {"Authorization": "Bearer t"}
        self.http = TestClient(app, base_url="http://127.0.0.1", headers=headers)
        self.order: list[tuple[str, str]] = []
        real = self.backend.vms.power

        def power(uuid: str, action: Any) -> None:
            self.order.append((action, self.backend.state.vm(uuid).name))
            real(uuid, action)

        self.backend.vms.power = power  # type: ignore[method-assign]

    def add(self, folder: str, name: str) -> str:
        body = {"name": name, "folder": folder, "profile": "linux", "disk_gib": 1,
                "disk_bus": "virtio",
                "iso": None, "existing_disk": None, "disk_format": "qcow2", "preallocate": False,
                "uefi": False, "secure_boot": False, "tpm": False,
                "memory_mib": 512, "vcpus": 1, "nics": []}  # fmt: skip
        (self.root / folder).mkdir(parents=True, exist_ok=True)
        answer = self.http.post("/api/vms", json=body)
        assert answer.status_code == 201, answer.text
        return str(answer.json()["uuid"])

    def run(self, action: str, folder: str) -> dict[str, Any]:
        answer = self.http.post(f"/api/labs/{action}", json={"folder": folder})
        assert answer.status_code == 202, answer.text
        for _ in range(500):
            task: dict[str, Any] = self.http.get(f"/api/tasks/{answer.json()['id']}").json()
            if task["state"] != "running":
                return task
            time.sleep(0.01)
        raise AssertionError("never ends")


@pytest.fixture
def lab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Lab:
    monkeypatch.setattr(labs, "_TICK", 0.01)
    return Lab(tmp_path)


def test_a_folder_starts_in_order_and_stops_the_other_way(lab: Lab) -> None:
    client, files, dc = (lab.add("AD", n) for n in ("Client", "Fichiers", "DC"))
    router = lab.add("AD/Réseau", "Pare-feu")
    lab.add("Autre", "Ailleurs")
    places = [
        {"uuid": dc, "rank": 1, "pause": 0},
        {"uuid": router, "rank": 1},
        {"uuid": files, "rank": 2},
    ]
    assert lab.http.put("/api/labs/places", json={"vms": places}).status_code == 204
    shown = lab.http.get("/api/labs", params={"folder": "AD"}).json()
    assert [(v["name"], v["rank"]) for v in shown] == [
        ("DC", 1), ("Pare-feu", 1), ("Fichiers", 2), ("Client", None),
    ]  # fmt: skip

    lab.backend.state.vm(files).state = "running"  # started by hand: left alone
    assert lab.run("start", "AD")["result"] == {"started": ["DC", "Pare-feu", "Client"]}
    assert [n for _a, n in lab.order] == ["DC", "Pare-feu", "Client"]
    lab.order.clear()
    assert lab.run("stop", "AD")["state"] == "done"
    assert lab.order == [("shutdown", n) for n in ("Client", "Fichiers", "DC", "Pare-feu")]
    assert lab.backend.state.vm(client).state == "shutoff"


def test_the_next_rank_waits_and_nothing_follows_a_failure(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = lab.add("L", "a"), lab.add("L", "b")
    waits: list[float] = []
    monkeypatch.setattr(labs, "_wait", lambda _task, seconds, over=None: waits.append(seconds))
    places = [{"uuid": first, "rank": 1, "pause": 30}, {"uuid": second, "rank": 2, "pause": 60}]
    lab.http.put("/api/labs/places", json={"vms": places})
    lab.run("start", "L")
    assert waits == [30]  # nobody waits after the last one

    for uuid in (first, second):
        lab.backend.state.vm(uuid).state = "shutoff"

    def broken(uuid: str, action: str) -> None:
        raise RuntimeError("no memory left")

    lab.backend.vms.power = broken  # type: ignore[method-assign]
    task = lab.run("start", "L")
    assert (task["error_code"], task["error_detail"]) == ("lab.stopped_at", "a: no memory left")
    assert lab.backend.state.vm(second).state == "shutoff"


def test_a_system_that_does_not_stop_is_never_cut(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = lab.add("L", "a"), lab.add("L", "b")
    lab.http.put("/api/labs/places", json={"vms": [{"uuid": first, "rank": 1}]})
    lab.run("start", "L")
    monkeypatch.setattr(labs, "STOP_WAIT_S", 0.05)
    asked: list[tuple[str, str]] = []
    lab.backend.vms.power = lambda uuid, action: asked.append((uuid, action))  # type: ignore[method-assign]
    task = lab.run("stop", "L")
    assert (task["error_code"], task["error_detail"]) == ("lab.still_running", "b")
    assert asked == [(second, "shutdown")]


def test_what_is_refused(lab: Lab) -> None:
    (lab.root / "vide").mkdir()
    assert code(lab.http.post("/api/labs/start", json={"folder": "vide"})) == "lab.empty"
    assert code(lab.http.post("/api/labs/start", json={"folder": "../x"})) == "library.invalid_name"
    for bad in ({"rank": 0}, {"rank": 100}, {"pause": -1}, {"pause": 601}):
        body = {"vms": [{"uuid": "x", **bad}]}
        assert lab.http.put("/api/labs/places", json=body).status_code == 422
