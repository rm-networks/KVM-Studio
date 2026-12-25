"""Another KVM Studio, driven through the LAN sharing of a real backend process."""

from __future__ import annotations

import json
import socket
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from kvmstudio.app import create_app
from kvmstudio.auth import accounts
from kvmstudio.config import Config
from kvmstudio.peers.peers import peers_path
from kvmstudio.shell.backend_process import BackendProcess
from kvmstudio.tls import ensure_certificate

from .fake_backend import FakeBackend

PASSWORD = "correct horse"


@pytest.fixture(scope="module")
def peer(tmp_path_factory: pytest.TempPathFactory) -> Iterator[int]:
    """The port of the colleague's KVM Studio, with one VM ("test")."""
    tmp = tmp_path_factory.mktemp("peer")
    with pytest.MonkeyPatch.context() as env:
        env.setenv("XDG_CONFIG_HOME", str(tmp))
        env.setenv("DBUS_SYSTEM_BUS_ADDRESS", "unix:path=/nonexistent")
        # Else sharing asks the desktop to open the firewall, and waits for an answer.
        env.setenv("KVMSTUDIO_HELPER_SOCKET", str(tmp / "no-helper.sock"))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port: int = sock.getsockname()[1]
        path = tmp / "config.toml"
        path.write_text(
            f'[libvirt]\nuri = "test:///default"\n[web]\nshare_on_lan = true\nhttps_port = {port}\n'
        )
        accounts.put("guest", "guest", PASSWORD)
        backend = BackendProcess(path, "desktop", "t")
        backend.start()
        yield port
        backend.stop()


@pytest.fixture
def http(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    app = create_app(Config(), FakeBackend(), "t", mode="web")
    return TestClient(app, base_url="http://127.0.0.1", headers={"Authorization": "Bearer t"})


def _code(answer: Any) -> str:
    return str(answer.json()["error"]["code"])


def _connect(http: TestClient, port: int, password: str = PASSWORD) -> Any:
    body = {"host": "127.0.0.1", "port": port, "password": password}
    first = http.post("/api/peers", json=body)
    if first.status_code != 409:
        return first
    # Its certificate is its own: shown first, before the password leaves.
    assert _code(first) == "pve.unknown_certificate"
    seen = first.json()["error"]["detail"]
    return http.post("/api/peers", json={**body, "accepted_fingerprint": seen})


def test_the_vms_of_a_colleague(http: TestClient, peer: int) -> None:
    assert _code(_connect(http, peer, "wrong")) == "peer.login_failed"
    assert http.get("/api/peers").json() == []
    answer = _connect(http, peer)
    assert answer.status_code == 201, answer.text
    known = http.get("/api/peers").json()
    assert [(p["host"], p["port"], p["connected"]) for p in known] == [("127.0.0.1", peer, True)]
    assert PASSWORD not in peers_path().read_text()
    base = f"/api/peers/{known[0]['id']}/api"

    vm = http.get(f"{base}/vms").json()[0]
    assert (vm["name"], vm["state"]) == ("test", "running")
    assert http.post(f"{base}/vms/{vm['uuid']}/power/pause").status_code == 204
    assert http.get(f"{base}/vms").json()[0]["state"] == "paused"
    assert http.get(f"{base}/vms/{vm['uuid']}/hardware").json()["memory_mib"] > 0
    # Its errors come back as they are.
    refused = http.patch(f"{base}/vms/{vm['uuid']}", json={"name": "a/b"})
    assert refused.status_code == 422
    # The rights are those of a guest there.
    assert _code(http.post(f"{base}/vms/{vm['uuid']}/export", json={})) == "auth.guest_forbidden"
    # How busy their computer is, but not where anything is on it.
    summary = http.get(f"{base}/host/summary").json()
    assert summary["memory_total"] > 0
    assert summary["uptime"] > 0
    assert _code(http.get(f"{base}/host/usage")) == "peer.not_relayed"
    # Nor anything our interface has no use for.
    for path in ("preferences", "peers", "auth/logout", "session/running", "vms%2F..%2Fsharing"):
        assert _code(http.get(f"{base}/{path}")) == "peer.not_relayed", path

    # A session the peer dropped is opened again.
    client = http.app.state.peers.client(known[0]["id"])  # type: ignore[attr-defined]
    client.request("POST", "/api/auth/logout")
    assert http.get(f"{base}/vms").status_code == 200

    # Why the console cannot open is the word of the peer.
    with (
        http.websocket_connect(
            f"ws://127.0.0.1{base}/vms/{vm['uuid']}/console", subprotocols=["binary", "kvmstudio.t"]
        ) as ws,
        pytest.raises(WebSocketDisconnect) as closed,
    ):
        ws.receive_bytes()
    assert 4400 <= closed.value.code < 4600

    peer_id = known[0]["id"]
    assert http.patch(f"/api/peers/{peer_id}", json={"name": "Office"}).status_code == 204
    assert http.get("/api/peers").json()[0]["name"] == "Office"
    assert http.patch("/api/peers/nope", json={"name": "x"}).status_code == 404
    assert http.post(f"/api/peers/{peer_id}/disconnect").status_code == 204
    assert _code(http.get(f"{base}/vms")) == "peer.signed_out"
    assert http.delete(f"/api/peers/{peer_id}").status_code == 204
    assert _code(http.get(f"{base}/vms")) == "peer.unknown"


def test_a_changed_certificate_is_told(http: TestClient, peer: int, tmp_path: Path) -> None:
    _connect(http, peer)
    (tmp_path / "other").mkdir()
    cert, _key = ensure_certificate(["127.0.0.1"], folder=tmp_path / "other")
    known = json.loads(peers_path().read_text())
    known[0]["certificate"] = cert.read_text()
    peers_path().write_text(json.dumps(known))
    body = {"host": "127.0.0.1", "port": peer, "password": PASSWORD}
    assert _code(http.post("/api/peers", json=body)) == "pve.certificate_changed"
