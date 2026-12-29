"""Servers filed in folders of the library."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from kvmstudio.app import create_app
from kvmstudio.config import Config, config_dir
from kvmstudio.peers.peers import Peer
from kvmstudio.pve.servers import Server

from .answers import code
from .fake_backend import FakeBackend

URL = "/api/server-folders"


def test_servers_of_every_kind_are_filed() -> None:
    app = create_app(Config(), FakeBackend(), "t", mode="web")
    http = TestClient(app, base_url="http://127.0.0.1", headers={"Authorization": "Bearer t"})
    app.state.pve_servers._save([Server(id="p", host="pve.lan", username="root@pam")])
    app.state.esxi_servers._save([Server(id="esxi-e", host="esxi.lan", username="root")])
    app.state.peers._save([Peer(id="k", host="desk.lan")])

    def put(servers: list[str], folder: str) -> dict[str, str]:
        answer = http.put(URL, json={"servers": servers, "folder": folder})
        assert answer.status_code == 200, answer.text
        found: dict[str, str] = answer.json()
        return found

    assert http.get(URL).json() == {}
    assert put(["p", "k"], "Paris") == {"p": "Paris", "k": "Paris"}
    assert put(["esxi-e"], "Lab é") == {"p": "Paris", "k": "Paris", "esxi-e": "Lab é"}
    assert put(["k"], "") == {"p": "Paris", "esxi-e": "Lab é"}
    assert http.get(URL).json() == {"p": "Paris", "esxi-e": "Lab é"}

    assert code(http.put(URL, json={"servers": ["x"], "folder": "Paris"})) == "pve.no_server"
    bad = http.put(URL, json={"servers": ["p"], "folder": "a/b"})
    assert (bad.status_code, code(bad)) == (422, "library.invalid_name")

    # A server forgotten leaves its folder at the next change.
    assert http.delete("/api/pve/servers/p").status_code == 204
    assert put(["k"], "Paris") == {"esxi-e": "Lab é", "k": "Paris"}


def test_servers_keep_the_order_they_are_given() -> None:
    app = create_app(Config(), FakeBackend(), "t", mode="web")
    http = TestClient(app, base_url="http://127.0.0.1", headers={"Authorization": "Bearer t"})
    app.state.pve_servers._save([Server(id="p", host="pve.lan", username="root@pam")])
    app.state.peers._save([Peer(id="k", host="desk.lan")])
    order = f"{URL}/order"

    assert http.get(order).json() == []
    assert http.put(order, json={"servers": ["k", "p", "k"]}).status_code == 204
    assert http.get(order).json() == ["k", "p"]
    assert code(http.put(order, json={"servers": ["x"]})) == "pve.no_server"
    assert http.get(order).json() == ["k", "p"]
    (config_dir() / "server-order.json").write_text('{"k": 1}')
    assert http.get(order).json() == []


def test_a_damaged_file_files_nothing() -> None:
    from kvmstudio.services import server_folders

    path: Path = config_dir() / "server-folders.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    for text in ("{", "[]", '{"a": 1, "b": "../x"}'):
        path.write_text(text)
        assert server_folders.load() == {}


def test_what_is_folded_up_stays_so() -> None:
    app = create_app(Config(), FakeBackend(), "t", mode="web")
    http = TestClient(app, base_url="http://127.0.0.1", headers={"Authorization": "Bearer t"})
    closed = f"{URL}/closed"
    assert http.get(closed).json() == []
    nodes = ["pdm-1", "esxi-1/esx1.lan", "folder/Été"]
    assert http.put(closed, json={"nodes": nodes}).status_code == 204
    assert http.get(closed).json() == nodes
    assert http.put(closed, json={"nodes": ["x" * 301]}).status_code == 422
    (config_dir() / "server-closed.json").write_text("not json")
    assert http.get(closed).json() == []
