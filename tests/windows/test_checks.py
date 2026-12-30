"""What Help > Check This Computer says of Windows."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from kvmstudio.backend.errors import Denied, Unsupported
from kvmstudio.backend.windows import host, programs, wire
from kvmstudio.backend.windows.system import Adapter

from .lab import FakeSystem

WIFI = Adapter("{W}", "Wi-Fi", "", b"\x02wifi!", wireless=True, connected=True, default=True)
CABLE = Adapter("{C}", "Ethernet", "", b"\x02wire!", wireless=False, connected=True, default=False)


@pytest.mark.parametrize(
    ("missing", "closed", "level", "opened"),
    [
        (True, False, "warn", []),
        # Installed for the administrators only.
        (False, True, "fail", [r"\Device\NPF_{C}"]),
        (False, False, "ok", [r"\Device\NPF_{C}"]),
    ],
)
def test_npcap(
    monkeypatch: pytest.MonkeyPatch, missing: bool, closed: bool, level: str, opened: list[str]
) -> None:
    tried = []

    def available() -> None:
        if missing:
            raise Unsupported("net.needs_npcap", "")

    def check(device: str, own: bytes) -> None:
        assert own == CABLE.mac
        tried.append(device)
        if closed:
            raise Denied("net.card_closed", "no permission")

    monkeypatch.setattr(wire, "available", available)
    monkeypatch.setattr(wire, "check", check)
    monkeypatch.setattr(programs, "find_programs", lambda: None)
    system = FakeSystem()
    system.cards = [WIFI, CABLE]
    info = SimpleNamespace(hypervisor_version="11.1")
    checks = host.Setup(system, None, lambda: info).host_checks()  # type: ignore[arg-type,return-value]
    found = {c.id: c.level for c in checks}
    assert (found["npcap"], tried) == (level, opened)
