"""Accounts of LAN sharing kept to some VMs: they reach these, and learn of no other."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from kvmstudio.app import create_app
from kvmstudio.auth import accounts
from kvmstudio.auth.guest import GuestSessions, LoginLimiter
from kvmstudio.auth.roles import Sharing, limited_allows
from kvmstudio.backend.types import DiskRef
from kvmstudio.config import Config, StorageSettings
from kvmstudio.events import concerns

from .answers import code
from .fake_backend import FakeBackend

PASSWORD = "correct horse"
SECRET = "Comptabilité"


class Shared:
    def __init__(self, tmp_path: Path) -> None:
        self.backend = FakeBackend()
        root = tmp_path / "KVM-Studio" / "VM"
        add = self.backend.state.add_vm
        self.uuids = {}
        for folder, name in (("Labo/Web", "web"), ("Direction", SECRET), ("Direction", "paie")):
            (root / folder / name).mkdir(parents=True)
            disk = DiskRef("disk", "file", str(root / folder / name / "d.qcow2"), "vda", False, ())
            self.uuids[name] = add(name, disks=[disk], metadata={"folder": folder}).uuid
        self.mine, self.other = self.uuids["web"], self.uuids[SECRET]
        config = Config(storage=StorageSettings(vm_default_location=tmp_path))
        sharing = Sharing(60443, GuestSessions(), LoginLimiter(5))
        self.app = create_app(config, self.backend, "t", mode="web", sharing=sharing)
        self.http = TestClient(self.app, base_url="https://192.168.1.20:60443")

    def login(self, role: Any = "guest", vms: list[str] | None = None) -> None:
        accounts.put("lea", role, PASSWORD, [self.mine] if vms is None else vms)
        body = {"user": "lea", "password": PASSWORD}
        assert self.http.post("/api/auth/login", json=body).status_code == 204

    def routes(self) -> list[tuple[str, str]]:
        return [
            (method.upper(), path)
            for path, operations in self.app.openapi()["paths"].items()
            for method in operations
            if not path.startswith("/api/auth/") and path != "/api/health"
        ]


@pytest.fixture
def shared(tmp_path: Path) -> Iterator[Shared]:
    made = Shared(tmp_path)
    with made.http:
        yield made


def test_it_sees_its_vms_and_the_folders_on_the_way(shared: Shared) -> None:
    shared.login()
    assert [vm["uuid"] for vm in shared.http.get("/api/vms").json()] == [shared.mine]
    library = shared.http.get("/api/library").json()
    assert (library["folders"], library["order"]) == (["Labo", "Labo/Web"], {})
    assert shared.http.get("/api/info").json()["limited"] is True
    shared.login(vms=[])
    assert shared.http.get("/api/vms").json() == []


def test_it_uses_its_vm(shared: Shared) -> None:
    shared.login()
    url = f"/api/vms/{shared.mine}"
    assert shared.http.post(f"{url}/power/start").status_code == 204
    assert shared.backend.state.vm(shared.mine).state == "running"
    assert shared.http.get(f"{url}/hardware").status_code == 200
    assert shared.http.get(f"{url}/snapshots").status_code == 200


def test_no_route_reaches_another_vm(shared: Shared) -> None:
    shared.login()
    before = {u: shared.backend.state.vm(u).state for u in shared.uuids.values()}
    closed = 0
    for method, path in shared.routes():
        if "{uuid}" not in path:
            continue
        for uuid in (shared.other, shared.other.upper(), shared.mine + "%20"):
            concrete = re.sub(r"\{[^}]+\}", "start", path.replace("{uuid}", uuid))
            answer = shared.http.request(method, concrete, json={})
            assert answer.status_code in (403, 404), (method, concrete, answer.status_code)
        closed += 1
    assert closed > 60
    assert {u: shared.backend.state.vm(u).state for u in shared.uuids.values()} == before


def test_what_is_open_is_named_and_the_rest_is_closed(shared: Shared) -> None:
    shared.login()
    opened = set()
    for method, path in shared.routes():
        concrete = re.sub(r"\{[^}]+\}", "x", path.replace("{uuid}", shared.mine))
        if limited_allows(method, concrete):
            if "{uuid}" not in path:
                opened.add((method, path))
            continue
        answer = shared.http.request(method, concrete, json={})
        assert answer.status_code == 403, (method, path, answer.status_code)
    assert opened == {
        ("GET", "/api/info"), ("GET", "/api/profiles"), ("GET", "/api/profiles/guess"),
        ("GET", "/api/host"), ("GET", "/api/host/summary"), ("GET", "/api/host/usage"),
        ("GET", "/api/networks"),
        ("GET", "/api/isos"), ("GET", "/api/isos/access"), ("GET", "/api/library"),
        ("GET", "/api/vms"), ("GET", "/api/tasks/{task_id}"),
        ("POST", "/api/tasks/{task_id}/cancel"),
    }  # fmt: skip
    for method, path in (
        ("POST", "/api/vms"), ("DELETE", f"/api/vms/{shared.mine}"), ("POST", "/api/handover/out"),
        ("POST", f"/api/vms/{shared.mine}/clone"), ("GET", "/api/files"),
        ("DELETE", "/api/library/folders"), ("PUT", f"/api/vms/{shared.mine}/template"),
    ):  # fmt: skip
        assert code(shared.http.request(method, path, json={})) == "auth.limited"


def test_nothing_it_reads_names_another_vm(shared: Shared) -> None:
    shared.login()
    shared.backend.state.vm(shared.other).metadata["linked_to"] = shared.mine
    for method, path in shared.routes():
        if method == "GET":
            url = re.sub(r"\{[^}]+\}", "x", path.replace("{uuid}", shared.mine))
            text = shared.http.get(url).text
            assert SECRET not in text, url
            assert "Direction" not in text, url
            assert shared.other not in text, url
    # Its disks carry linked clones it does not know of: it starts them in no way.
    url = f"/api/vms/{shared.mine}"
    assert shared.http.get(f"{url}/linked-clones").json() == {"names": ["?"]}
    for force in ("false", "true"):
        answer = shared.http.post(f"{url}/power/start", params={"force": force})
        assert code(answer) == "vm.has_linked_clones"
        assert SECRET not in answer.text


def test_it_takes_no_file_that_is_already_there(shared: Shared) -> None:
    shared.login()
    file = str(shared.backend.state.vm(shared.other).disks[0].path)
    answer = shared.http.post(f"/api/vms/{shared.mine}/disks", json={"existing": file})
    assert code(answer) == "auth.limited"


def test_consoles_and_events_of_its_vms_only(shared: Shared) -> None:
    shared.login()
    for kind in ("console", "serial"):
        address = f"wss://192.168.1.20:60443/api/vms/{shared.other}/{kind}"
        with (
            pytest.raises(WebSocketDisconnect) as refused,
            shared.http.websocket_connect(address, subprotocols=["binary"]),
        ):
            pass
        assert refused.value.code == 4401
    kept = frozenset([shared.mine])
    for message, expected in (
        ({"type": "vm.changed", "vm": {"uuid": shared.other}}, False),
        ({"type": "vm.changed", "vm": {"uuid": shared.mine}}, True),
        ({"type": "console.viewers", "uuid": shared.other, "count": 1}, False),
        ({"type": "snapshots.changed", "uuid": shared.mine}, True),
        ({"type": "memory.over", "used": 1, "limit": 1}, False),
        ({"type": "library.changed"}, True),
    ):
        assert concerns(message, kept) is expected
        assert concerns(message, None)


def test_one_that_only_looks_may_be_kept_to_some_vms_too(shared: Shared) -> None:
    shared.login("viewer")
    assert [vm["uuid"] for vm in shared.http.get("/api/vms").json()] == [shared.mine]
    refused = shared.http.post(f"/api/vms/{shared.mine}/power/start")
    assert code(refused) == "auth.viewer_forbidden"
    assert shared.http.get(f"/api/vms/{shared.other}/hardware").status_code == 404


def test_the_owner_says_which_vms(shared: Shared) -> None:
    headers = {"Authorization": "Bearer t"}
    with TestClient(shared.app, base_url="http://127.0.0.1", headers=headers) as local:
        url = "/api/sharing/accounts/lea"

        def put(**body: Any) -> int:
            return int(local.put(url, json={"role": "guest", **body}).status_code)

        def known() -> Any:
            return local.get("/api/sharing").json()["accounts"][0]["vms"]

        assert put(password=PASSWORD, vms=[shared.mine]) == 204
        assert known() == [shared.mine]
        # A new password or another role does not open the other VMs.
        assert put(password=PASSWORD + "2") == 204
        assert put(role="viewer") == 204
        assert known() == [shared.mine]
        assert put(vms=["../x"]) == 422
        assert put(vms=None) == 204
        assert known() is None
