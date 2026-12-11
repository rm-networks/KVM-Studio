"""`kvm-studio --check`: validate the configuration and the host setup."""

from __future__ import annotations

from pathlib import Path

from .backend.select import open_platform
from .backend.types import CheckLevel
from .config import Config

_LABELS: dict[CheckLevel, str] = {"ok": " OK ", "warn": "WARN", "fail": "FAIL"}


def run(config: Config, config_path: Path) -> int:
    results = open_platform().environment_checks(config, config_path)
    for r in results:
        print(f"[{_LABELS[r.level]}] {r.item}: {r.message}")
    return 1 if any(r.level == "fail" for r in results) else 0
