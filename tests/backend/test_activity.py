"""The activity log (F-118): what is told, what never is."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from kvmstudio.backend.linux.connection import LibvirtConnection
from kvmstudio.services import activity
from kvmstudio.services.activity import Activity, Entry

from .test_guest import PASSWORD, app_with_sharing, lan, sharing  # noqa: F401 (fixtures)


def test_every_change_is_told_or_known_to_be_quiet(client: TestClient) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    for path, operations in app.openapi()["paths"].items():
        concrete = path.replace("{", "").replace("}", "")
        for method in operations:
            if method != "get":
                found = activity.kind_of(method.upper(), concrete)
                quiet = activity.QUIET.match(concrete)
                assert found or quiet, f"{method} {path} is not in the activity log"


@pytest.fixture
def kept_vm(conn: LibvirtConnection) -> Iterator[None]:
    """The test hypervisor is shared by the tests of a process: its VM comes back."""
    xml = conn.run(lambda c: c.lookupByName("test").XMLDesc())
    yield
    conn.run(lambda c: c.createXML(xml))
    conn.run(lambda c: c.defineXML(xml))


@pytest.mark.usefixtures("kept_vm")
def test_a_vm_is_named_even_once_deleted(client: TestClient, auth: dict[str, str]) -> None:
    uuid = client.get("/api/vms", headers=auth).json()[0]["uuid"]
    assert client.post(f"/api/vms/{uuid}/power/poweroff", headers=auth).status_code == 204
    assert client.post(f"/api/vms/{uuid}/power/poweroff", headers=auth).status_code == 409
    assert client.request("DELETE", f"/api/vms/{uuid}", headers=auth).status_code < 300
    shown = client.get("/api/activity", headers=auth).json()
    assert [(e["kind"], e["target"], e["detail"]) for e in shown] == [
        ("vm.delete", "test", ""),
        ("vm.power", "test", "poweroff"),
        ("vm.power", "test", "poweroff"),
    ]
    assert [e["error"] is None for e in shown] == [True, False, True]
    assert {e["who"] for e in shown} == {"owner"}


def test_no_token_no_line(client: TestClient, auth: dict[str, str]) -> None:
    assert client.post("/api/vms", json={}).status_code == 401
    assert client.get("/api/activity", headers=auth).json() == []


def test_the_file_is_private_and_bounded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(activity, "MAX_FILE", 400)
    log = Activity(tmp_path / "state" / "activity.jsonl")
    for i in range(20):
        log.add(Entry(float(i), "vm.power", target=f"vm\n{i}"))
    if os.name == "posix":
        assert log.path.stat().st_mode & 0o777 == 0o600
    assert sum(f.stat().st_size for f in log.path.parent.iterdir()) < 1200
    latest = log.latest(3)
    assert [e.target for e in latest] == ["vm 19", "vm 18", "vm 17"]  # one line each


def test_a_damaged_line_is_left_out(tmp_path: Path) -> None:
    log = Activity(tmp_path / "activity.jsonl")
    log.add(Entry(1.0, "login"))
    with log.path.open("a") as out:
        out.write('{"time": 2.0, "ki\n[]\n' + json.dumps({"time": "x"}) + "\n")
    assert [e.kind for e in log.latest(10)] == ["login"]


@pytest.mark.parametrize(
    ("method", "path", "kind"),
    [
        ("POST", "/api/pve/servers", "server.connect"),
        ("POST", "/api/pve/servers/a/upload", "vm.copy"),
        ("POST", "/api/pve/servers/a/vms/100/transfer", "vm.copy"),
        ("DELETE", "/api/esxi/servers/esxi-a/vms/4", "vm.delete"),
        ("DELETE", "/api/peers/a", "server.forget"),
        ("POST", "/api/networks/import", "network.create"),
        ("PUT", "/api/networks/LAN/forwards", "network.edit"),
        ("DELETE", "/api/vms/a/disks/vdb", "vm.hardware"),
        ("POST", "/api/pve/servers/a/vms/100/terminal", "server.shell"),
    ],
)
def test_the_kind_of_an_action(method: str, path: str, kind: str) -> None:
    found = activity.kind_of(method, path)
    assert found is not None
    assert found[0] == kind


def test_a_guest_is_told_by_name_and_address(
    lan: TestClient,  # noqa: F811
    app_with_sharing: FastAPI,  # noqa: F811
) -> None:
    for word in ("wrong one", PASSWORD):
        lan.post("/api/auth/login", json={"password": word})
    lan.post("/api/uninstall", json={})
    lan.post("/api/auth/logout")
    lan.post("/api/auth/logout")  # nobody is there any more: nothing to tell
    log: Activity = app_with_sharing.state.activity
    told = [(e.kind, e.error) for e in reversed(log.latest(10))]
    assert told == [
        ("login", "auth.bad_password"),
        ("login", None),
        ("uninstall", "auth.guest_forbidden"),
        ("logout", None),
    ]
    # The name only once the password was right.
    who = [e.who for e in reversed(log.latest(10))]
    assert who == ["testclient", *["guest (testclient)"] * 3]
    assert PASSWORD not in log.path.read_text()
    assert "wrong one" not in log.path.read_text()
