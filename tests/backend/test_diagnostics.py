"""Help > Diagnostics: what it finds, and what its report keeps to itself."""

from __future__ import annotations

import base64
import getpass
import logging
import socket
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from kvmstudio.app import create_app
from kvmstudio.config import Config, IsoLibrary, StorageSettings
from kvmstudio.services import bluescreen, diagnostics, journal

from .conftest import TOKEN
from .fake_backend import FakeBackend
from .helpers import AUTH

LOG = r"""
dump|2026-12-20T10:11:12Z|0x0000007e (0xffffffffc0000005, 0x1, 0x2, 0x3)|C:\Windows\MEMORY.DMP
stop|2026-12-20T10:10:59Z|0x0000007e|
stop|2026-12-19T08:00:00Z|0x000000ef|
stop|2026-12-18T08:00:00Z|0x00000000|
something else
"""


def test_blue_screens_are_told_once_and_a_power_cut_is_none() -> None:
    found = bluescreen.read(LOG)
    assert [(s.code, s.time) for s in found] == [
        ("0x0000007e", "2026-12-20T10:11:12Z"),
        ("0x000000ef", "2026-12-19T08:00:00Z"),
    ]
    assert found[0].parameters.startswith("0xffffffffc0000005")
    assert found[0].dump == r"C:\Windows\MEMORY.DMP"


@pytest.fixture
def config(tmp_path: Path) -> Config:
    (tmp_path / "KVM-Studio" / "VM").mkdir(parents=True)
    return Config(
        storage=StorageSettings(vm_default_location=tmp_path),
        iso_libraries=[IsoLibrary(name="gone", path=tmp_path / "nowhere")],
    )


def _client(backend: FakeBackend, config: Config) -> TestClient:
    return TestClient(create_app(config, backend, TOKEN, mode="web"), base_url="http://127.0.0.1")


def _codes(answer: dict[str, Any]) -> set[str]:
    return {f["code"] for f in answer["findings"]}


def test_what_is_missing_is_found(config: Config) -> None:
    backend = FakeBackend()
    answer = _client(backend, config).get("/api/diagnostics", headers=AUTH)
    assert answer.status_code == 200
    codes = _codes(answer.json())
    assert {"iso.missing", "vm.none"} <= codes
    assert codes & {"room.ok", "room.low", "room.none"}
    assert not codes & {"part.failed", "part.too_long"}


def test_a_part_that_fails_leaves_the_others(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fails(*_: object) -> None:
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(diagnostics, "_storage", fails)
    monkeypatch.setattr(diagnostics, "PART_TIMEOUT_S", 0.3)
    monkeypatch.setattr(diagnostics, "_networks", lambda _b: time.sleep(1))
    found = _client(FakeBackend(), config).get("/api/diagnostics", headers=AUTH).json()["findings"]
    told = {(f["part"], f["code"], f["about"]) for f in found}
    assert ("storage", "part.failed", "host.disk_error") in told
    assert ("networks", "part.too_long", "") in told
    assert any(f["part"] == "vms" for f in found)


def test_the_report_names_no_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket, "gethostname", lambda: "salle-7")
    monkeypatch.setattr(getpass, "getuser", lambda: "camille")
    monkeypatch.setenv("HOME", "/home/camille")
    text = diagnostics.anonymous(
        "salle-7 camille /home/camille/KVM web web-2 10.0.0.8 fe80:0:0:1::8 52:54:00:aa:bb:cc"
        " 127.0.0.1 website",
        ["web", "web-2"],
    )
    assert text == "<host> <user> ~/KVM vm-2 vm-1 <address> <address> <mac> 127.0.0.1 website"


def test_the_system_keeps_its_name(config: Config) -> None:
    """Seen with a VM named Fedora, on Fedora."""
    known = {"System": "Fedora Linux 45"}
    text = diagnostics.report(FakeBackend(), [], known)
    assert "System: Fedora Linux 45\n" in text
    assert text.index("System:") < text.index("[host]") < text.index("[log]")


def test_the_log_is_private_and_holds_no_password(tmp_path: Path) -> None:
    path = tmp_path / "state" / "kvm-studio.log"
    handler = journal.keep(path)
    assert handler is not None
    try:
        logging.getLogger("kvmstudio.test").error("refused: password=hunter2 for x")
        logging.getLogger("kvmstudio.test").info("nothing")
    finally:
        logging.getLogger().removeHandler(handler)
        handler.close()
    text = path.read_text()
    assert "refused" in text
    assert "hunter2" not in text
    assert "nothing" not in text
    assert path.stat().st_mode & 0o777 == 0o600
    assert journal.errors_since(time.strftime("%Y-%m-%d"), path) == 1
    assert journal.errors_since("2999-01-01", path) == 0


def test_a_windows_guest_is_asked(config: Config) -> None:
    ran: list[dict[str, Any]] = []

    class Guest:
        def run(self, command: list[str]) -> tuple[int, str]:
            script = base64.b64decode(command[-1]).decode("utf-16-le")
            ran.append({"script": script})
            return 0, LOG

    assert len(bluescreen.blue_screens(Guest())) == 2  # type: ignore[arg-type]
    assert "WER-SystemErrorReporting" in ran[0]["script"]
