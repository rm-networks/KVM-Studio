#!/usr/bin/env python3
"""Checks every lab of this folder, and writes index.json, the list the interface reads."""

from __future__ import annotations

import sys
from pathlib import Path

LABS = Path(__file__).resolve().parent
sys.path.insert(0, str(LABS.parent / "backend"))

from kvmstudio.errors import ApiException  # noqa: E402
from kvmstudio.services import lab_catalogue  # noqa: E402


def main() -> int:
    found = {}
    for path in sorted(LABS.glob("*.json")):
        if path.stem == "index":
            continue
        try:
            found[path.stem] = lab_catalogue.parse(path.read_bytes())
        except ApiException as exc:
            sys.stderr.write(f"{path.name}: {exc.detail}\n")
            return 1
    (LABS / "index.json").write_text(lab_catalogue.index(found), encoding="utf-8")
    sys.stdout.write(f"{len(found)} labs\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
