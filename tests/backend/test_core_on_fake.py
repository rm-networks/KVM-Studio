"""The core on a backend that is not libvirt.

The HTTP API, the library and the live events run here on the in-memory
backend of the tests: nothing in the core needs libvirt to work.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi.testclient import TestClient

from kvmstudio.app import create_app
from kvmstudio.backend.types import DiskRef
from kvmstudio.config import Config
from kvmstudio.events import EventHub
from kvmstudio.services import library as library_service
from kvmstudio.services import vm_view

from .conftest import TOKEN
from .fake_backend import FakeBackend

AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _client(backend: FakeBackend, config: Config, frontend_dir: Path) -> TestClient:
    app = create_app(config, backend, TOKEN, mode="web", frontend_dir=frontend_dir)
    return TestClient(app, base_url="http://127.0.0.1")


def test_the_api_lists_and_starts_vms(lib_config: Config, frontend_dir: Path) -> None:
    backend = FakeBackend()
    vm = backend.state.add_vm("Router", memory_mib=1024)
    client = _client(backend, lib_config, frontend_dir)

    listed = client.get("/api/vms", headers=AUTH).json()
    assert [(v["name"], v["state"], v["memory_mib"]) for v in listed] == [
        ("Router", "shutoff", 1024)
    ]
    assert client.post(f"/api/vms/{vm.uuid}/power/start", headers=AUTH).status_code == 204
    assert backend.state.vm(vm.uuid).state == "running"
    again = client.post(f"/api/vms/{vm.uuid}/power/start", headers=AUTH)
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "libvirt.invalid_state"


def test_the_api_reports_a_missing_vm(lib_config: Config, frontend_dir: Path) -> None:
    client = _client(FakeBackend(), lib_config, frontend_dir)
    answer = client.get("/api/vms/00000000-0000-4000-8000-0000000000ff/hardware", headers=AUTH)
    assert answer.status_code == 404
    assert answer.json()["error"]["code"] == "libvirt.no_domain"


def test_the_api_edits_hardware(lib_config: Config, frontend_dir: Path) -> None:
    backend = FakeBackend()
    backend.networks.restore_defaults()
    vm = backend.state.add_vm("Web")
    client = _client(backend, lib_config, frontend_dir)
    body = {"memory_mib": 4096, "vcpus": 4}
    assert client.put(
        f"/api/vms/{vm.uuid}/hardware/cpu-memory", json=body, headers=AUTH
    ).json() == {"restart_required": False}
    added = client.post(f"/api/vms/{vm.uuid}/nics", json={"network": "kvmnet8"}, headers=AUTH)
    assert added.status_code == 201
    hardware = client.get(f"/api/vms/{vm.uuid}/hardware", headers=AUTH).json()
    assert (hardware["memory_mib"], hardware["vcpus"]) == (4096, 4)
    assert [n["network"] for n in hardware["nics"]] == ["kvmnet8"]


def test_a_vm_folder_moves_with_its_files(library: Path, lib_config: Config) -> None:
    """The library moves the files on disk and asks the backend to point at them."""
    backend = FakeBackend()
    vm_dir = library / "Old" / "DB"
    vm_dir.mkdir(parents=True)
    (vm_dir / "DB.qcow2").write_bytes(b"disk")
    (library / "New").mkdir()
    disk = DiskRef("disk", "file", str(vm_dir / "DB.qcow2"), "vda", False, (), "qcow2")
    vm = backend.state.add_vm("DB", disks=[disk], metadata={"folder": "Old"})

    entry = vm_view.one_vm(backend, lib_config, vm.uuid)
    assert entry is not None
    assert (entry.folder, entry.managed) == ("Old", True)
    assert library_service.move_vm(backend, lib_config, vm.uuid, "New") == "New"

    moved = library / "New" / "DB" / "DB.qcow2"
    assert moved.read_bytes() == b"disk"
    record = backend.vms.record(vm.uuid)
    assert [d.path for d in record.disks] == [str(moved)]
    assert record.metadata["folder"] == "New"


def test_events_of_the_backend_reach_the_sockets() -> None:
    backend = FakeBackend()
    described: list[str] = []

    def describe(uuid: str) -> dict[str, object] | None:
        described.append(uuid)
        return {"uuid": uuid}

    hub = EventHub(backend, describe)

    async def run() -> list[dict[str, object]]:
        await hub.start()
        queue = hub.subscribe()
        vm = backend.state.add_vm("Events")
        backend.vms.power(vm.uuid, "start")
        backend.vms.undefine(vm.uuid, delete_nvram=False)
        received = [await asyncio.wait_for(queue.get(), 2) for _ in range(3)]
        await hub.stop()
        return received

    received = asyncio.run(run())
    # A removal is told at once, a change once the VM is read again: any order.
    assert sorted(str(m["type"]) for m in received) == ["vm.changed", "vm.changed", "vm.removed"]
    assert backend.state.sinks == []
