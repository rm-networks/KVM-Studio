"""The log of KVM Studio itself: what went wrong, for Help > Diagnostics (F-131).

One small file in the state folder, readable by the account only. Passwords and
tokens a message may repeat are masked before they are written.
"""

from __future__ import annotations

import logging
import logging.handlers
import os
import re
from pathlib import Path

from ..config import state_dir
from .activity import masked

NAME = "kvm-studio.log"
MAX_BYTES = 512 * 1024
# In one report: the end is what matters.
LAST_LINES = 200
_STARTS = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d ")


def log_path() -> Path:
    return state_dir() / NAME


class _Masked(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return masked(super().format(record))


class _Private(logging.handlers.RotatingFileHandler):
    def _open(self):  # type: ignore[no-untyped-def]
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
        return os.fdopen(os.open(self.baseFilename, flags, 0o600), "a", encoding="utf-8")


def keep(path: Path | None = None) -> logging.Handler | None:
    """From now on, warnings and errors are written; without a place to, they are not."""
    path = path or log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = _Private(path, maxBytes=MAX_BYTES, backupCount=1, encoding="utf-8")
    except OSError:
        return None
    handler.setLevel(logging.WARNING)
    handler.setFormatter(
        _Masked("%(asctime)s %(levelname)s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")
    )
    logging.getLogger().addHandler(handler)
    return handler


def last_lines(count: int = LAST_LINES, path: Path | None = None) -> list[str]:
    try:
        text = (path or log_path()).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return text.splitlines()[-count:]


def errors_since(day: str, path: Path | None = None) -> int:
    """How many entries were written from this day on (2026-01-31)."""
    return sum(1 for line in last_lines(5000, path) if _STARTS.match(line) and line[:10] >= day)
