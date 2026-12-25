"""The tutorials of the interface: whether they are offered, and which were seen."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, StringConstraints

from ..config import state_dir
from ..context import Context
from ..private_files import write_private

router = APIRouter(prefix="/tutorials", tags=["tutorials"])

_lock = threading.Lock()
MAX_SEEN = 100

TutorialId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z-]{0,29}$")]


class Tutorials(BaseModel):
    # The choice of the Preferences. A tutorial asked for in Help plays all the same.
    offered: bool
    seen: list[str]


def _path() -> Path:
    return state_dir() / "tutorials.json"


def _seen() -> list[str]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [str(name) for name in data] if isinstance(data, list) else []


@router.get("")
def tutorials(ctx: Context) -> Tutorials:
    return Tutorials(offered=ctx.config.ui.tutorials, seen=_seen())


@router.put("/{name}")
def seen(ctx: Context, name: TutorialId) -> Tutorials:
    with _lock:
        known = _seen()
        if name not in known and len(known) < MAX_SEEN:
            write_private(_path(), json.dumps([*known, name]).encode())
    return tutorials(ctx)
