from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from kvmstudio.backend.linux import helper_client, setup
from kvmstudio.backend.linux import networks as net
from kvmstudio.backend.linux.connection import LibvirtConnection
from kvmstudio.backend.types import HostCard
from kvmstudio.config import Config, StorageSettings

from .helpers import AUTH, touch

WIFI = HostCard("wlan0", "", wireless=True, connected=True, default=True)
CABLE = HostCard("enp3s0", "", wireless=False, connected=False, default=False)
WIRED = HostCard("enp4s0", "", wireless=False, connected=True, default=False)


@pytest.fixture(autouse=True)
def quiet_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """Do not read the interfaces of the machine running the tests."""
    monkeypatch.setattr(net, "host_subnets", lambda: [])
    monkeypatch.setattr(net, "interface_names", lambda: {"lo", "virbr0"})
    monkeypatch.setattr(net, "host_cards", lambda: [WIFI, CABLE, WIRED])


def fake_host(root: Path, *, vmx: bool, nested: str | None) -> Path:
    flags = "fpu sse2 vmx" if vmx else "fpu sse2"
    touch(root / "proc" / "cpuinfo").write_text(f"processor\t: 0\nflags\t\t: {flags}\n")
    if vmx:
        touch(root / "dev" / "kvm")
        params = root / "sys" / "module" / "kvm_intel" / "parameters"
        params.mkdir(parents=True)
        if nested is not None:
            (params / "nested").write_text(nested + "\n")
    return root


def levels(checks: list[setup.Check]) -> dict[str, str]:
    return {c.id: c.level for c in checks}


def test_host_checks_on_a_kvm_host(conn: LibvirtConnection, tmp_path: Path) -> None:
    checks = setup.host_checks(conn, fake_host(tmp_path, vmx=True, nested="Y"))
    assert levels(checks) == {"cpu": "ok", "kvm": "ok", "nested": "ok", "libvirt": "ok"}
    assert checks[0].detail == "intel"


def test_host_checks_without_virtualization(conn: LibvirtConnection, tmp_path: Path) -> None:
    checks = setup.host_checks(conn, fake_host(tmp_path, vmx=False, nested=None))
    assert levels(checks) == {"cpu": "warn", "kvm": "fail", "nested": "warn", "libvirt": "ok"}


def test_nested_disabled(conn: LibvirtConnection, tmp_path: Path) -> None:
    checks = setup.host_checks(conn, fake_host(tmp_path, vmx=True, nested="N"))
    assert levels(checks)["nested"] == "warn"


def test_status_and_default_networks(client: TestClient) -> None:
    status = client.get("/api/setup", headers=AUTH).json()
    assert status["needed"] is True
    assert {n["name"]: n["exists"] for n in status["networks"]} == {
        "kvmnet0": False,
        "kvmnet1": False,
        "kvmnet8": False,
    }
    # The wired card in use, even when this computer goes out by Wi-Fi.
    assert status["networks"][0]["card"] == "enp4s0"
    created = client.post("/api/setup/networks", headers=AUTH).json()
    assert created == ["kvmnet0", "kvmnet1", "kvmnet8"]
    # Existing networks are never touched again.
    assert client.post("/api/setup/networks", headers=AUTH).json() == []
    status = client.get("/api/setup", headers=AUTH).json()
    assert all(n["exists"] for n in status["networks"])
    for name in ("kvmnet0", "kvmnet1", "kvmnet8"):
        assert client.delete(f"/api/networks/{name}", headers=AUTH).status_code == 204


@pytest.mark.parametrize(("cards", "problem"), [([WIFI], "wifi"), ([], "no_card")])
def test_no_bridge_without_a_wired_card(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, cards: list[HostCard], problem: str
) -> None:
    monkeypatch.setattr(net, "host_cards", lambda: cards)
    bridged = client.get("/api/setup", headers=AUTH).json()["networks"][0]
    assert (bridged["name"], bridged["exists"], bridged["problem"]) == ("kvmnet0", False, problem)
    assert client.post("/api/setup/networks", headers=AUTH).json() == ["kvmnet1", "kvmnet8"]
    for name in ("kvmnet1", "kvmnet8"):
        assert client.delete(f"/api/networks/{name}", headers=AUTH).status_code == 204


def test_session_uri_needs_no_group() -> None:
    assert setup.libvirt_group_state("qemu:///session") == "not_needed"


def test_join_libvirt_group(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []
    group = ["not_member"]
    monkeypatch.setattr(setup, "libvirt_group_state", lambda uri: group[0])

    def fake_call(op: str, params: dict[str, Any]) -> dict[str, Any]:
        calls.append((op, params))
        group[0] = "relogin"
        return {}

    monkeypatch.setattr(helper_client, "call", fake_call)
    r = client.post("/api/setup/libvirt-group", headers=AUTH)
    # Its sockets were opened to the account: no need to log in again.
    assert r.json() == {"libvirt_group": "member"}
    # Nothing identifying the user is sent: the helper asks the kernel.
    assert calls == [("join_libvirt", {})]


def test_join_libvirt_group_when_already_member(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(setup, "libvirt_group_state", lambda uri: "member")
    monkeypatch.setattr(helper_client, "call", lambda op, params: pytest.fail("called"))
    assert client.post("/api/setup/libvirt-group", headers=AUTH).json() == {
        "libvirt_group": "member"
    }


def test_join_libvirt_group_without_helper(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(setup, "libvirt_group_state", lambda uri: "not_member")
    monkeypatch.setenv("KVMSTUDIO_HELPER_SOCKET", str(tmp_path / "none.sock"))
    r = client.post("/api/setup/libvirt-group", headers=AUTH)
    assert (r.status_code, r.json()["error"]["code"]) == (503, "helper.unavailable")


def test_what_the_package_brings_is_checked(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    missing = {"xorriso", "nft"}
    monkeypatch.setattr(
        setup.shutil, "which", lambda name, path: None if name in missing else f"/usr/bin/{name}"
    )
    monkeypatch.setattr(setup, "in_flatpak", lambda: False)
    monkeypatch.setattr(setup, "installed_from_package", lambda: False)
    assert [(c.id, c.level, c.detail) for c in setup.installation_checks()] == [
        ("programs", "warn", "xorriso, nft")
    ]
    monkeypatch.setattr(setup, "installed_from_package", lambda: True)
    monkeypatch.setattr(setup, "network_manager_rule", lambda: None)
    missing.clear()
    helper = tmp_path / "helper.sock"
    monkeypatch.setenv("KVMSTUDIO_HELPER_SOCKET", str(helper))
    assert [c.level for c in setup.installation_checks()] == ["ok", "warn"]
    helper.touch()
    assert [c.level for c in setup.installation_checks()] == ["ok", "ok"]
    monkeypatch.setattr(setup, "in_flatpak", lambda: True)
    assert setup.installation_checks() == []


def test_the_folder_of_the_vms_is_checked(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def folder() -> list[str]:
        checks = client.get("/api/setup", headers=AUTH).json()["checks"]
        return [c["level"] for c in checks if c["id"] == "folder"]

    context = client.app.state.context  # type: ignore[attr-defined]
    assert folder() == []  # the assistant asks for it first
    context.config = Config(storage=StorageSettings(vm_default_location=tmp_path / "vms"))
    assert folder() == ["fail"]
    (tmp_path / "vms").mkdir()
    assert folder() == ["ok"]
    monkeypatch.setattr("kvmstudio.api.setup.os.access", lambda *_: False)
    assert folder() == ["warn"]
