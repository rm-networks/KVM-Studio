"""Accounts of LAN sharing: login, lockout, and the rights checked on every route."""

from __future__ import annotations

import re
import stat
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.routing import APIWebSocketRoute
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from kvmstudio.app import create_app
from kvmstudio.auth import accounts
from kvmstudio.auth.guest import GuestSessions, LoginLimiter
from kvmstudio.auth.roles import Sharing, guest_forbidden
from kvmstudio.backend.linux.connection import LibvirtConnection
from kvmstudio.config import Config, IsoLibrary

from .conftest import TOKEN

PASSWORD = "correct horse"
OWNER = {"Authorization": f"Bearer {TOKEN}"}
LAN = "https://192.168.1.20:60443"


@pytest.fixture
def sharing() -> Sharing:
    return Sharing(https_port=60443, sessions=GuestSessions(), limiter=LoginLimiter(5))


@pytest.fixture
def app_with_sharing(
    config: Config, conn: LibvirtConnection, frontend_dir: Path, sharing: Sharing
) -> FastAPI:
    return create_app(config, conn, TOKEN, mode="web", frontend_dir=frontend_dir, sharing=sharing)


@pytest.fixture
def lan(app_with_sharing: FastAPI) -> Iterator[TestClient]:
    accounts.put("guest", "guest", PASSWORD)
    with TestClient(app_with_sharing, base_url=LAN) as client:
        yield client


@pytest.fixture
def guest_client(lan: TestClient) -> TestClient:
    assert lan.post("/api/auth/login", json={"password": PASSWORD}).status_code == 204
    return lan


def test_passwords_are_stored_as_hashes_readable_by_the_user_only() -> None:
    accounts.put("lea", "viewer", PASSWORD)
    path = accounts.accounts_path()
    assert "$argon2" in path.read_text()
    assert PASSWORD not in path.read_text()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert accounts.check(" Lea ", PASSWORD) == accounts.find("lea")
    assert accounts.check("lea", "wrong") is None
    assert accounts.check("nobody", PASSWORD) is None
    assert accounts.check("", PASSWORD) is None


def test_the_single_password_of_before_is_the_guest_account() -> None:
    accounts.put("guest", "guest", PASSWORD)
    known = accounts.find("guest")
    assert known is not None
    accounts.accounts_path().unlink()
    accounts.former_path().write_text(f"{known.hash}\n")
    assert accounts.check("", PASSWORD) == known
    # Written in the new file with the next change, and only there.
    accounts.put("lea", "viewer", PASSWORD)
    assert [a.name for a in accounts.all_accounts()] == ["guest", "lea"]
    assert not accounts.former_path().exists()
    assert accounts.remove("guest")
    assert accounts.check("", PASSWORD) is None


def test_a_damaged_file_refuses_every_login() -> None:
    accounts.accounts_path().parent.mkdir(parents=True, exist_ok=True)
    accounts.former_path().write_text("$argon2id$damaged\n")
    assert accounts.check("", PASSWORD) is None
    accounts.accounts_path().write_text("{damaged")
    assert accounts.all_accounts() == []


def test_sessions_expire_after_inactivity() -> None:
    sessions = GuestSessions(idle=0.0)
    sid = sessions.open("10.0.0.2")
    assert not sessions.touch(sid)
    assert sessions.count() == 0


def test_lockout_after_too_many_failures(lan: TestClient) -> None:
    for _ in range(5):
        assert lan.post("/api/auth/login", json={"password": "nope"}).status_code == 401
    r = lan.post("/api/auth/login", json={"password": PASSWORD})
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "auth.locked"


def test_login_sets_a_secure_cookie(lan: TestClient) -> None:
    r = lan.post("/api/auth/login", json={"password": PASSWORD})
    cookie = r.headers["set-cookie"]
    for flag in ("HttpOnly", "Secure", "SameSite=strict"):
        assert flag.lower() in cookie.lower()
    assert lan.get("/api/auth/me").json() == {"role": "guest", "sharing": True}


def test_no_cookie_no_access(lan: TestClient) -> None:
    assert lan.get("/api/vms").status_code == 401


def test_login_only_on_the_lan_listener(app_with_sharing: FastAPI) -> None:
    accounts.put("guest", "guest", PASSWORD)
    with TestClient(app_with_sharing, base_url="http://127.0.0.1") as local:
        assert local.post("/api/auth/login", json={"password": PASSWORD}).status_code == 404


def test_guest_language_never_reaches_the_host(guest_client: TestClient, config: Config) -> None:
    # The guest's language stays in their browser: the preferences are the owner's.
    r = guest_client.put("/api/preferences", json={"ui": {"language": "fr"}})
    assert r.status_code == 403
    assert guest_client.get("/api/preferences").status_code == 403
    assert config.ui.language != "fr"
    assert guest_client.get("/api/info").json()["role"] == "guest"


def test_guest_manages_vms(guest_client: TestClient) -> None:
    assert guest_client.get("/api/vms").status_code == 200
    assert guest_client.get("/api/networks").status_code == 200
    assert guest_client.get("/api/info").status_code == 200


def _forbidden_routes(app: FastAPI) -> list[tuple[str, str]]:
    # From the OpenAPI schema: FastAPI versions differ in how app.routes
    # holds included routers.
    found = []
    for path, operations in app.openapi()["paths"].items():
        concrete = re.sub(r"\{[^}]+\}", "x", path)
        found += [(m.upper(), concrete) for m in sorted(operations) if guest_forbidden(m, concrete)]
    return found


def test_the_forbidden_list_covers_the_host(app_with_sharing: FastAPI) -> None:
    paths = {p for _m, p in _forbidden_routes(app_with_sharing)}
    for expected in (
        "/api/preferences",
        "/api/networks/x",
        "/api/networks/export",
        "/api/labs/map",
        "/api/labs/layout",
        "/api/labs/check",
        "/api/labs/file",
        "/api/labs/plan",
        "/api/labs/import",
        "/api/labs/catalogue",
        "/api/labs/catalogue/x",
        "/api/networks/diagnosis",
        "/api/networks/x/reservations",
        "/api/isos/access/fix",
        "/api/sharing",
        "/api/sharing/accounts/x",
        "/api/uninstall",
        "/api/plugins",
        "/api/plugins/x",
        "/api/plugins/x/allow",
        "/api/plugins/x/refuse",
        "/api/plugins/x/actions/x",
        "/api/plugins/servers",
        "/api/plugins/servers/x",
        "/api/plugins/servers/x/vms",
        "/api/plugins/servers/x/vms/x/power",
        "/api/tutorials",
        "/api/tutorials/x",
        "/api/scripts",
        "/api/scripts/x",
        "/api/scripts/x/run",
        "/api/scripts/vms",
        "/api/updates",
        "/api/updates/check",
        "/api/updates/install",
        "/api/diagnostics",
        "/api/diagnostics/disks",
        "/api/vms/x/blue-screens",
        "/api/restart",
        "/api/setup",
        "/api/vms/x/import",
        "/api/vms/x/files/send",
        "/api/vms/x/files/fetch",
        "/api/pve/servers/x/vms/x/files/send",
        "/api/esxi/servers",
        "/api/esxi/servers/x/vms/x/console",
        "/api/keyring",
        "/api/peers",
        "/api/server-folders",
        "/api/server-folders/order",
        "/api/pve/servers/x/vms/x/lock",
        "/api/pve/servers/x/nodes/x/storages/x",
        "/api/easy-install",
        "/api/easy-install/media",
        "/api/easy-install/regions",
        "/api/copies/unfinished",
        "/api/copies/unfinished/x",
        "/api/peers/x/disconnect",
        "/api/pve/servers/x/nodes/x/shell",
        "/api/usb",
        "/api/pci",
        "/api/vms/x/passthrough",
        "/api/vms/x/passthrough/pci/x",
        "/api/vms/x/passthrough/folders",
        "/api/vms/x/usb",
        "/api/vms/x/usb/x/x",
        "/api/library/folders/open",
    ):
        assert expected in paths


def test_every_forbidden_route_answers_403(
    guest_client: TestClient, app_with_sharing: FastAPI
) -> None:
    routes = _forbidden_routes(app_with_sharing)
    assert len(routes) > 20
    for method, path in routes:
        r = guest_client.request(method, path, json={})
        assert r.status_code == 403, (method, path, r.status_code)
        assert r.json()["error"]["code"] == "auth.guest_forbidden"


def test_what_a_guest_knows_of_the_host(
    guest_client: TestClient, config: Config, tmp_path: Path
) -> None:
    config.storage.vm_default_location = tmp_path
    (tmp_path / "KVM-Studio/VM").mkdir(parents=True)
    config.iso_libraries = [
        IsoLibrary(name="ISO", path=tmp_path),
        IsoLibrary(name="Gone", path=tmp_path / "unplugged"),
    ]
    answer = guest_client.get("/api/host/summary")
    assert answer.status_code == 200
    found = answer.json()
    assert set(found) == {
        "version", "cpu_model", "cpus", "cpu_cores", "cpu_percent", "memory_used", "memory_total",
        "disk_used", "disk_total", "uptime", "storages",
    }  # fmt: skip
    assert [s["name"] for s in found["storages"]] == ["ISO", "KVM-Studio"]
    assert all(set(s) == {"name", "used", "total"} for s in found["storages"])
    assert str(tmp_path) not in answer.text
    assert str(Path.home()) not in answer.text
    # Nothing can be changed there, and the rest of the host stays closed.
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        assert guest_client.request(method, "/api/host/summary", json={}).status_code == 405
    assert guest_client.get("/api/host/usage").json()["memory_total"] > 0


def test_guest_cards_only_on_kvmnet_networks(guest_client: TestClient) -> None:
    vm = guest_client.get("/api/vms").json()[0]["uuid"]
    r = guest_client.post(f"/api/vms/{vm}/nics", json={"network": "default", "model": "virtio"})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "auth.guest_network"


def test_owner_token_only_from_this_computer(app_with_sharing: FastAPI) -> None:
    auth = {"Authorization": f"Bearer {TOKEN}"}
    with TestClient(app_with_sharing, base_url=LAN, client=("192.168.1.30", 5000)) as remote:
        assert remote.get("/api/preferences", headers=auth).status_code == 401


def test_host_header_is_checked_on_the_loopback_listener(app_with_sharing: FastAPI) -> None:
    with TestClient(app_with_sharing, base_url="http://127.0.0.1") as local:
        assert local.get("/api/health", headers={"host": "evil.example"}).status_code == 400
    with TestClient(app_with_sharing, base_url=LAN) as remote:
        assert remote.get("/api/health", headers={"host": "kvm.lan:60443"}).status_code == 200


def test_the_owner_keeps_the_accounts(app_with_sharing: FastAPI) -> None:
    with TestClient(app_with_sharing, base_url="http://127.0.0.1", headers=OWNER) as local:

        def put(name: str, **body: str) -> tuple[int, str]:
            r = local.put(f"/api/sharing/accounts/{name}", json={"role": "guest", **body})
            return r.status_code, r.json()["error"]["code"] if r.content else ""

        assert local.get("/api/sharing").json()["accounts"] == []
        assert put("lea", password="short")[0] == 422
        assert put("lea", password=f" {PASSWORD}") == (422, "sharing.bad_password")
        assert put("lea") == (422, "sharing.no_password")
        assert put("Not a name", password=PASSWORD) == (422, "sharing.bad_name")
        assert put("lea", password=PASSWORD) == (204, "")
        assert put("lea", role="viewer") == (204, "")  # the password stays
        assert accounts.check("lea", PASSWORD) is not None
        state = local.get("/api/sharing").json()
        assert state["accounts"] == [{"name": "lea", "role": "viewer", "vms": None}]
        assert (state["active"], state["guests"]) == (True, 0)
        assert local.delete("/api/sharing/accounts/lea").status_code == 204
        assert local.delete("/api/sharing/accounts/lea").status_code == 404


def test_a_viewer_reads_and_changes_nothing(lan: TestClient, app_with_sharing: FastAPI) -> None:
    accounts.put("lea", "viewer", PASSWORD)
    body = {"user": "Lea", "password": PASSWORD}
    assert lan.post("/api/auth/login", json=body).status_code == 204
    assert lan.get("/api/auth/me").json()["role"] == "viewer"
    assert lan.get("/api/vms").status_code == 200
    asked = 0
    for path, operations in app_with_sharing.openapi()["paths"].items():
        concrete = re.sub(r"\{[^}]+\}", "x", path)
        for method in operations:
            if concrete.startswith("/api/auth/") or method == "get":
                continue
            r = lan.request(method.upper(), concrete, json={})
            assert r.status_code == 403, (method, concrete)
            asked += 1
    assert asked > 100
    assert lan.get("/api/preferences").status_code == 403
    assert lan.post("/api/auth/logout").status_code == 204


def test_an_account_that_changes_is_logged_out_alone(
    lan: TestClient, app_with_sharing: FastAPI, sharing: Sharing
) -> None:
    lea = sharing.sessions.open("10.0.0.2", "lea", "guest")
    tom = sharing.sessions.open("10.0.0.3", "tom", "guest")
    with TestClient(app_with_sharing, base_url="http://127.0.0.1", headers=OWNER) as local:
        change = {"role": "viewer", "password": PASSWORD}
        assert local.put("/api/sharing/accounts/lea", json=change).status_code == 204
        assert [s["account"] for s in local.get("/api/sharing/sessions").json()] == ["tom"]
    assert not sharing.sessions.alive(lea)
    assert sharing.sessions.alive(tom)


def test_events_socket_with_the_guest_cookie(guest_client: TestClient) -> None:
    with guest_client.websocket_connect(
        "wss://192.168.1.20:60443/ws/events", subprotocols=["kvmstudio.events"]
    ) as socket:
        assert socket.accepted_subprotocol == "kvmstudio.events"


def test_events_socket_refused_without_a_cookie(lan: TestClient) -> None:
    with (
        pytest.raises(WebSocketDisconnect) as exc,
        lan.websocket_connect(
            "wss://192.168.1.20:60443/ws/events", subprotocols=["kvmstudio.events"]
        ),
    ):
        pass
    assert exc.value.code == 4401


def test_websocket_routes_check_the_role(app_with_sharing: FastAPI) -> None:
    sockets = [r.path for r in app_with_sharing.routes if isinstance(r, APIWebSocketRoute)]
    assert sorted(sockets) == [
        "/api/esxi/servers/{server_id}/console",
        "/api/peers/{peer_id}/api/vms/{uuid}/console",
        "/api/peers/{peer_id}/api/vms/{uuid}/serial",
        "/api/pve/servers/{server_id}/console",
        "/api/vms/{uuid}/console",
        "/api/vms/{uuid}/serial",
        "/ws/events",
    ]


@pytest.mark.parametrize(
    "origin",
    ["https://192.168.1.20:8443", "http://192.168.1.20:60443", "https://evil.example", "null"],
)
def test_events_socket_refused_from_another_origin(guest_client: TestClient, origin: str) -> None:
    with (
        pytest.raises(WebSocketDisconnect) as exc,
        guest_client.websocket_connect(
            "wss://192.168.1.20:60443/ws/events",
            subprotocols=["kvmstudio.events"],
            headers={"Origin": origin},
        ),
    ):
        pass
    assert exc.value.code == 1008


def test_events_socket_from_our_own_page(guest_client: TestClient) -> None:
    with guest_client.websocket_connect(
        "wss://192.168.1.20:60443/ws/events",
        subprotocols=["kvmstudio.events"],
        headers={"Origin": "https://192.168.1.20:60443"},
    ) as socket:
        assert socket.accepted_subprotocol == "kvmstudio.events"


def test_local_events_socket_checks_the_origin(client: TestClient) -> None:
    protocols = ["kvmstudio.events", f"kvmstudio.{TOKEN}"]
    for origin in ("http://127.0.0.1:80", "http://localhost:80"):
        with client.websocket_connect(
            "ws://127.0.0.1/ws/events", subprotocols=protocols, headers={"Origin": origin}
        ) as socket:
            assert socket.accepted_subprotocol == "kvmstudio.events"
    with (
        pytest.raises(WebSocketDisconnect) as exc,
        client.websocket_connect(
            "ws://127.0.0.1/ws/events",
            subprotocols=protocols,
            headers={"Origin": "http://127.0.0.1:8000"},
        ),
    ):
        pass
    assert exc.value.code == 1008


def _closing_code(socket: Any) -> int:
    """What was still on its way is read first."""
    try:
        while True:
            socket.receive_text()
    except WebSocketDisconnect as exc:
        return exc.code


def test_the_owner_sees_the_guests_and_logs_one_out(
    guest_client: TestClient, app_with_sharing: FastAPI, sharing: Sharing
) -> None:
    owner = TestClient(app_with_sharing, base_url="http://127.0.0.1", headers=OWNER)
    other = sharing.sessions.open("192.168.1.31")
    listed = owner.get("/api/sharing/sessions").json()
    assert {s["address"] for s in listed} == {"testclient", "192.168.1.31"}
    # What opens a session is never shown, and guests see nothing of this.
    assert other not in str(listed)
    assert guest_client.get("/api/sharing/sessions").status_code == 403
    (mine,) = [s["id"] for s in listed if s["address"] == "testclient"]
    assert guest_client.delete(f"/api/sharing/sessions/{mine}").status_code == 403

    with guest_client.websocket_connect(
        "wss://192.168.1.20:60443/ws/events", subprotocols=["kvmstudio.events"]
    ) as socket:
        assert owner.delete(f"/api/sharing/sessions/{mine}").status_code == 204
        assert _closing_code(socket) == 4401
    assert guest_client.get("/api/vms").status_code == 401
    assert sharing.sessions.alive(other)
    assert owner.delete(f"/api/sharing/sessions/{mine}").status_code == 404


def test_a_new_password_closes_the_open_sockets(
    guest_client: TestClient, app_with_sharing: FastAPI
) -> None:
    owner = TestClient(app_with_sharing, base_url="http://127.0.0.1", headers=OWNER)
    with guest_client.websocket_connect(
        "wss://192.168.1.20:60443/ws/events", subprotocols=["kvmstudio.events"]
    ) as socket:
        changed = owner.put(
            "/api/sharing/accounts/guest", json={"role": "guest", "password": "another one"}
        )
        assert changed.status_code == 204
        assert _closing_code(socket) == 4401


def test_a_session_ends_even_in_use() -> None:
    sessions = GuestSessions(longest=0.05)
    sid = sessions.open("10.0.0.2")
    assert sessions.touch(sid)
    time.sleep(0.06)
    assert not sessions.touch(sid)
