from __future__ import annotations

from pathlib import Path

import pytest

from kvmstudio.backend.common import meters
from kvmstudio.backend.linux import usage


def test_figures_of_proc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "meminfo").write_text(
        "MemTotal: 1000 kB\nMemFree: 100 kB\nMemAvailable: 400 kB\nHugePages_Total: 0\n"
    )
    _host(tmp_path, ["0"], {})
    (tmp_path / "net/dev").write_text("Inter-|\n face |\n")
    (tmp_path / "uptime").write_text("90061.52 100.00\n")
    stat = tmp_path / "stat"
    stat.write_text("cpu  100 0 100 700 100 0 0 0 50 0\ncpu0 1 1\n")
    # Between the two readings: 60 busy ticks, 40 idle ones.
    monkeypatch.setattr(
        "kvmstudio.backend.common.meters.time.sleep",
        lambda _s: stat.write_text("cpu  150 0 110 730 110 0 0 0 80 0\n"),
    )
    meter = usage.UsageMeter(tmp_path, tmp_path)
    found = meter.usage(tmp_path)
    assert found.cpu_percent == 60.0
    assert (found.memory_used, found.memory_total) == (600 * 1024, 1000 * 1024)
    assert found.network is None
    assert found.uptime == 90061
    assert 0 < found.disk_used <= found.disk_total
    # Asked again at once: the same figure, not a reading of a few ticks.
    stat.write_text("cpu  150 0 110 731 110 0 0 0 80 0\n")
    assert meter.cpu_percent() == 60.0


def _host(folder: Path, siblings: list[str], cards: dict[str, bool]) -> None:
    (folder / "cpuinfo").write_text("processor\t: 0\nmodel name\t: Some   CPU  @ 2GHz\n")
    (folder / "net").mkdir(exist_ok=True)
    for number, text in enumerate(siblings):
        topology = folder / f"devices/system/cpu/cpu{number}/topology"
        topology.mkdir(parents=True)
        (topology / "thread_siblings_list").write_text(text + "\n")
    for name, physical in cards.items():
        (folder / "class/net" / name / ("device" if physical else "bridge")).mkdir(parents=True)


@pytest.mark.parametrize(
    ("siblings", "expected"),
    [
        (["0,2", "1,3", "0,2", "1,3"], (2, 4)),
        (["0", "1"], (2, 2)),  # no hyper-threading, or turned off
        (["0-1", "0-1", "2", "3"], (3, 4)),  # cores of two kinds
    ],
)
def test_cores_are_not_threads(
    tmp_path: Path, siblings: list[str], expected: tuple[int, int]
) -> None:
    _host(tmp_path, siblings, {})
    found = usage.processor(tmp_path, tmp_path)
    assert (found.model, found.cores, found.threads) == ("Some CPU @ 2GHz", *expected)


def test_an_unknown_topology_gives_no_number_of_cores(tmp_path: Path) -> None:
    found = usage.processor(tmp_path, tmp_path)
    assert (found.model, found.cores) == ("", None)
    assert found.threads


def test_the_same_bytes_are_counted_once(tmp_path: Path) -> None:
    _host(tmp_path, ["0"], {"ens18": True, "kvmnet0": False, "vnet3": False})
    head = "Inter-| Receive | Transmit\n face |bytes ...\n"
    line = "{}: {} 1 0 0 0 0 0 0 {} 1 0 0 0 0 0 0\n"
    (tmp_path / "net/dev").write_text(
        head
        + line.format("    lo", 5, 5)
        + line.format(" ens18", 1000, 200)
        + line.format("kvmnet0", 1000, 200)
        + line.format(" vnet3", 900, 100)
    )
    assert usage.traffic(tmp_path, tmp_path) == {"ens18": (1000, 200)}


def test_rates_of_the_network(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [100.0]
    monkeypatch.setattr("kvmstudio.backend.common.meters.time.monotonic", lambda: clock[0])
    monkeypatch.setattr(
        "kvmstudio.backend.common.meters.time.sleep", lambda s: clock.__setitem__(0, clock[0] + s)
    )
    seen: list[meters.Traffic] = [
        {"a": (0, 0)},
        {"a": (250, 500)},
        # A card plugged in meanwhile does not bring its past with it.
        {"a": (3250, 500), "b": (10**9, 10**9)},
        # Taken out, then back to zero.
        {"b": (0, 0)},
        {},
    ]
    meter = meters.NetworkMeter(lambda: seen.pop(0))
    assert meter.rates() == (1000, 2000)
    clock[0] += 3
    assert meter.rates() == (1000, 0)
    clock[0] += 3
    assert meter.rates() == (0, 0)
    clock[0] += 3
    assert meter.rates() is None
