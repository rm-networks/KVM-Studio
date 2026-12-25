"""A VM whose files a task is reading stays where it is, and as it is."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from kvmstudio.app import create_app
from kvmstudio.backend.types import DiskRef
from kvmstudio.config import Config, StorageSettings
from kvmstudio.services.tasks import Task, TaskRegistry

from .conftest import TOKEN
from .fake_backend import FakeBackend
from .helpers import AUTH


class Lab:
    def __init__(self, tmp_path: Path) -> None:
        self.backend, self.root = FakeBackend(), tmp_path / "KVM-Studio" / "VM"
        self.disk = self.root / "Labs" / "web" / "web.qcow2"
        self.disk.parent.mkdir(parents=True)
        (self.root / "Prod").mkdir()
        self.disk.write_bytes(b"x")
        disk = DiskRef("disk", "file", str(self.disk), "vda", False, (), "qcow2")
        self.uuid = self.backend.state.add_vm("web", disks=[disk]).uuid
        self.app = create_app(
            Config(storage=StorageSettings(vm_default_location=tmp_path)),
            self.backend,
            TOKEN,
            mode="web",
        )
        self.tasks: TaskRegistry = self.app.state.tasks
        self.end = threading.Event()

    def work(self, kind: str) -> Task:
        def wait(_task: Task) -> dict[str, Any]:
            self.end.wait(10)
            return {}

        return self.tasks.start(kind, wait, "web", vm=self.uuid)


@pytest.fixture
def lab(tmp_path: Path) -> Iterator[Lab]:
    made = Lab(tmp_path)
    yield made
    made.end.set()


def test_nothing_takes_the_files_away_from_a_task(lab: Lab) -> None:
    client = TestClient(lab.app, base_url="http://127.0.0.1", headers=AUTH)
    vm = f"/api/vms/{lab.uuid}"
    asked: list[tuple[str, str, dict[str, Any]]] = [
        ("DELETE", f"{vm}?files=true", {}),
        ("POST", f"{vm}/move", {"folder": "Prod"}),
        ("POST", f"{vm}/tidy", {}),
        ("POST", f"{vm}/import", {"folder": ""}),
        ("POST", f"{vm}/snapshots/before/revert", {}),
        ("DELETE", f"{vm}/snapshots/before", {}),
        ("DELETE", f"{vm}/lost-snapshots?name=before", {}),
        ("POST", "/api/library/folders/rename", {"path": "Labs", "name": "Tests"}),
        ("POST", "/api/library/folders/move", {"path": "Labs", "parent": "Prod"}),
        ("DELETE", "/api/library/folders?path=Labs", {}),
    ]
    lab.work("backup")
    for method, path, body in asked:
        answer = client.request(method, path, json=body)
        assert (answer.status_code, answer.json()["error"]["code"]) == (409, "vm.busy"), path
    assert lab.disk.exists()
    # Another folder is free, and so is this one once the task is over.
    assert client.delete("/api/library/folders?path=Prod").status_code == 200
    lab.end.set()
    while lab.tasks.running():
        pass
    assert client.delete(f"{vm}?files=true").status_code == 200
    assert not lab.disk.exists()


@pytest.mark.parametrize(
    ("first", "second", "together"),
    [
        ("clone", "clone", True),
        ("clone", "backup", True),
        ("backup", "backup", False),
        ("backup", "snapshot", False),
        ("snapshot", "export", False),
    ],
)
def test_the_tasks_that_go_together(lab: Lab, first: str, second: str, together: bool) -> None:
    lab.work(first)
    if together:
        lab.work(second)
    else:
        with pytest.raises(Exception, match=first):
            lab.work(second)
    assert len(lab.tasks.running()) == 1 + together
