"""Reading the answers of the API; imports nothing of a platform."""

from __future__ import annotations

from typing import Any


def code(answer: Any) -> str:
    return str(answer.json()["error"]["code"])
