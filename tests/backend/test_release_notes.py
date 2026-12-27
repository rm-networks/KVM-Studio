"""No version goes out without its notes, which come from CHANGELOG.md."""

from __future__ import annotations

import runpy
from pathlib import Path

import pytest

from kvmstudio import __version__
from kvmstudio.services import updates

ROOT = Path(__file__).parents[2]
notes = runpy.run_path(str(ROOT / ".github" / "scripts" / "release-notes.py"))["notes"]
TEXT = """# Changelog

## 1.2.4 (2026-12-24)

A summary, on
two lines.

Security:

- A door that stayed open, now
  closed.

Fixed:

- Something else.

## 1.2.3 (2026-12-20)

Before.
"""


def test_the_section_of_the_version_and_only_it() -> None:
    said = notes(TEXT, "1.2.4")
    assert said.startswith("A summary, on two lines.\n\n## Security\n\n- A door that stayed open")
    assert "now closed." in said
    assert "Before." not in said
    assert updates._SECURITY.search(said), "the application reads this heading"
    assert not updates._SECURITY.search(notes(TEXT, "1.2.3"))
    with pytest.raises(SystemExit):
        notes(TEXT, "1.2.5")


def test_this_version_has_its_notes() -> None:
    assert len(notes((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), __version__)) > 200
