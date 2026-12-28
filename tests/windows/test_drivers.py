"""The free drivers the person installs from KVM Studio."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from kvmstudio.backend import Failed, NotFound, Unsupported
from kvmstudio.backend.windows import drivers
from kvmstudio.services.tasks import Task

DATA = b"an installer"


@pytest.fixture
def runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[bytes]:
    """What was started, with a driver served from this computer."""
    source = tmp_path / "npcap-1.exe"
    source.write_bytes(DATA)
    found: list[bytes] = []

    def run(installer: Path) -> int:
        found.append(installer.read_bytes())
        return 0

    monkeypatch.setattr(drivers, "_run", run)
    driver = drivers.Driver(source.as_uri(), hashlib.sha256(DATA).hexdigest(), lambda: None)
    monkeypatch.setitem(drivers.DRIVERS, "npcap", driver)
    return found


def task() -> Task:
    return Task("1", "driver")


def test_the_installer_is_opened_once_checked(runs: list[bytes]) -> None:
    assert drivers.install("npcap")(task()) == {"driver": "npcap"}
    assert runs == [DATA]


def test_another_file_is_never_opened(runs: list[bytes], monkeypatch: pytest.MonkeyPatch) -> None:
    known = drivers.DRIVERS["npcap"]
    monkeypatch.setitem(drivers.DRIVERS, "npcap", drivers.Driver(known.url, "0" * 64, known.check))
    with pytest.raises(Failed) as refused:
        drivers.install("npcap")(task())
    assert refused.value.code == "update.damaged"
    assert runs == []


def test_an_installer_closed_before_its_end(
    runs: list[bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing() -> None:
        raise Unsupported("net.needs_npcap", "")

    known = drivers.DRIVERS["npcap"]
    monkeypatch.setitem(drivers.DRIVERS, "npcap", drivers.Driver(known.url, known.sha256, missing))
    with pytest.raises(Failed) as refused:
        drivers.install("npcap")(task())
    assert refused.value.code == "driver.not_installed"
    assert len(runs) == 1


def test_only_known_drivers() -> None:
    with pytest.raises(NotFound):
        drivers.install("other")  # type: ignore[arg-type]
    for driver in drivers.DRIVERS.values():
        assert driver.url.startswith("https://")
        assert len(driver.sha256) == 64
