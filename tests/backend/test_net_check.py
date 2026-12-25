"""The network diagnostics: what is found, and in which cases."""

from __future__ import annotations

import ipaddress
import socket
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from kvmstudio.app import create_app
from kvmstudio.backend.common import ping as pings
from kvmstudio.backend.errors import Unsupported
from kvmstudio.backend.types import HostCard, HostNetwork, NetworkSpec
from kvmstudio.config import Config
from kvmstudio.services import net_check

from .answers import code
from .fake_backend import FakeBackend

Found = list[tuple[str, str, str, str]]


def interface(name: str, address: str) -> tuple[str, ipaddress.IPv4Interface]:
    return name, ipaddress.IPv4Interface(address)


@pytest.fixture
def names(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    known = {"example.com": "192.0.2.80", "127.0.0.1": "127.0.0.1"}

    def find(host: str, port: int | None = None, *_a: Any) -> Any:
        if host not in known:
            raise socket.gaierror(-2, "unknown")
        return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", (known[host], port or 0))]

    monkeypatch.setattr(socket, "getaddrinfo", find)
    return known


@pytest.fixture
def backend(names: dict[str, str]) -> FakeBackend:
    """A computer whose network works, with a started NAT network."""
    del names
    backend = FakeBackend()
    state = backend.state
    state.cards = [HostCard("eth0", "", False, True, True)]
    backend.networks.create(
        "Lab", 8, NetworkSpec("nat", ipaddress.IPv4Network("192.168.8.0/24"), True, None)
    )
    lab = state.networks["Lab"].info
    state.network = HostNetwork(
        [interface("eth0", "10.0.0.5/24"), interface(lab.bridge or "", f"{lab.host_ip}/24")],
        "10.0.0.1",
        bridges=True,
        forwards=True,
    )
    state.answers = {"10.0.0.1": 0.5}
    return backend


def look(backend: FakeBackend, *target: Any) -> Found:
    return [(f.status, f.code, f.about, f.detail) for f in net_check.diagnose(backend, *target)]


def problems(backend: FakeBackend, *target: Any) -> list[str]:
    return [found[1] for found in look(backend, *target) if found[0] != "ok"]


def test_all_is_well(backend: FakeBackend) -> None:
    assert look(backend) == [
        ("ok", "card.on", "eth0", "10.0.0.5/24"),
        ("ok", "gateway.ok", "10.0.0.1", "0.5 ms"),
        ("ok", "dns.ok", "example.com", "192.0.2.80"),
        ("ok", "net.ok", "Lab", "192.168.8.0/24"),
    ]


def test_a_computer_without_a_network(backend: FakeBackend, names: dict[str, str]) -> None:
    del names["example.com"]
    backend.state.cards = [HostCard("eth0", "", False, False, False)]
    backend.state.network = replace(backend.state.network, gateway=None)
    assert problems(backend) == ["card.off", "card.none", "gateway.none", "dns.silent"]


def test_what_keeps_a_virtual_network_from_working(backend: FakeBackend) -> None:
    state = backend.state
    lab = state.networks["Lab"]
    state.network = HostNetwork(
        [interface("eth0", "192.168.8.7/24")], "10.0.0.1", bridges=True, forwards=False, docker=True
    )
    assert problems(backend) == ["net.overlap", "net.no_address", "net.no_forward", "net.docker"]
    lab.info = replace(lab.info, active=False)
    assert problems(backend) == ["net.off"]
    lab.info = replace(lab.info, active=True, kind="bridged", interface="wlan0")
    assert problems(backend) == ["net.no_card"]
    state.cards.append(HostCard("wlan0", "", True, True, False))
    assert "net.wifi" in problems(backend)


def test_a_computer_that_does_not_list_its_cards(
    backend: FakeBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing() -> list[HostCard]:
        raise Unsupported("net.needs_npcap", "Npcap is not installed")

    monkeypatch.setattr(backend.networks, "host_cards", missing)
    assert any(f.code == "net.ok" and f.about == "Lab" for f in net_check.diagnose(backend))


def test_a_computer_is_reached(backend: FakeBackend, names: dict[str, str]) -> None:
    names |= {"nas.lan": "127.0.0.1", "10.9.9.9": "10.9.9.9"}
    backend.state.answers["127.0.0.1"] = 0.1
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        assert look(backend, "nas.lan", port)[-2:] == [
            ("ok", "target.ok", "127.0.0.1", "0.1 ms"),
            ("ok", "port.open", f"127.0.0.1:{port}", ""),
        ]
    assert problems(backend, "nas.lan", port) == ["port.closed"]
    assert problems(backend, "10.9.9.9") == ["target.silent"]
    assert problems(backend, "nobody.lan", 22) == ["target.unknown"]


def test_a_target_is_never_an_option() -> None:
    app = create_app(Config(), FakeBackend(), "t", mode="web")
    http = TestClient(app, base_url="http://127.0.0.1", headers={"Authorization": "Bearer t"})
    for host in ("-f", "a b", "a;id", "$(id)", "x/../y", "a\n-f"):
        answer = http.post("/api/networks/diagnosis", json={"host": host})
        assert (answer.status_code, code(answer)) == (422, "net.bad_target"), host
    assert http.post("/api/networks/diagnosis", json={"port": 22}).status_code == 422


@pytest.mark.skipif(sys.platform == "win32", reason="a shell script stands for ping")
def test_the_answers_of_ping(tmp_path: Path) -> None:
    def said(text: str, status: int = 0) -> float | None:
        program = tmp_path / "ping"
        program.write_text(f"#!/bin/sh\necho '{text}'\nexit {status}\n")
        program.chmod(0o755)
        return pings.ping(str(program), "10.0.0.1")

    assert said("64 bytes from 10.0.0.1: icmp_seq=1 ttl=64 time=0.42 ms") == 0.42
    assert said("R\u00e9ponse de 10.0.0.1 : octets=32 temps<1ms TTL=128") == 1
    assert said("64\u00a0octets : icmp_seq=1 ttl=64 temps=0.674\u00a0ms") == 0.674
    # Windows ends well there.
    assert said("Reply from 10.0.0.9: Destination host unreachable.") is None
    assert said("2 packets transmitted, 0 received", 1) is None
    with pytest.raises(Unsupported):
        pings.ping(None, "10.0.0.1")
