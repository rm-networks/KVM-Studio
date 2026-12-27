"""The notes of a release: the section of its version in CHANGELOG.md.

    python release-notes.py 1.3.1

Fails when there is none: nothing is released without its notes. A heading "Security:"
in the section is what makes the application say that an update fixes security problems.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

CHANGELOG = Path(__file__).parents[2] / "CHANGELOG.md"
FILES = "https://github.com/rm-networks/KVM-Studio/blob/v{version}/"
HEADINGS = ("Security", "New", "Better", "Fixed")


def notes(text: str, version: str) -> str:
    found = re.search(
        rf"^## {re.escape(version)} \(\d{{4}}-\d\d-\d\d\)\n(.*?)(?=^## |\Z)", text, re.M | re.S
    )
    if found is None or not found[1].strip():
        raise SystemExit(f"CHANGELOG.md has no dated section for {version}")
    # GitHub breaks the lines of a release where the file breaks them.
    lines = re.sub(r"\n +(?=\S)", " ", found[1].strip())
    lines = re.sub(r"(?<=[^\n:])\n(?=[^\n-])", " ", lines)
    lines = re.sub(rf"^({'|'.join(HEADINGS)}):$", r"## \1", lines, flags=re.M)
    files = FILES.format(version=version)
    return (
        f"{lines}\n\n"
        f"[Changes of every version]({files}CHANGELOG.md), [tests]({files}docs/TESTS.md),"
        f" [what is supported]({files}docs/COMPATIBILITY.md).\n"
    )


if __name__ == "__main__":
    print(notes(CHANGELOG.read_text(encoding="utf-8"), sys.argv[1]), end="")
