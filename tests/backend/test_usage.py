from __future__ import annotations

from pathlib import Path

import pytest

from kvmstudio.backend.common import cpu_meter
from kvmstudio.backend.linux import usage


def test_figures_of_proc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "meminfo").write_text(
        "MemTotal: 1000 kB\nMemFree: 100 kB\nMemAvailable: 400 kB\nHugePages_Total: 0\n"
    )
    stat = tmp_path / "stat"
    stat.write_text("cpu  100 0 100 700 100 0 0 0 50 0\ncpu0 1 1\n")
    # Between the two readings: 60 busy ticks, 40 idle ones.
    monkeypatch.setattr(
        cpu_meter.time, "sleep", lambda _s: stat.write_text("cpu  150 0 110 730 110 0 0 0 80 0\n")
    )
    meter = usage.UsageMeter(tmp_path)
    found = meter.usage(tmp_path)
    assert found.cpu_percent == 60.0
    assert (found.memory_used, found.memory_total) == (600 * 1024, 1000 * 1024)
    assert 0 < found.disk_used <= found.disk_total
    # Asked again at once: the same figure, not a reading of a few ticks.
    stat.write_text("cpu  150 0 110 731 110 0 0 0 80 0\n")
    assert meter.cpu_percent() == 60.0
