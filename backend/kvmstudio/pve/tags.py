"""The tags of a VM, in the colours the web interface of the server gives them."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..errors import ApiException
from .client import PveClient

_COLOR_RE = re.compile(r"^[0-9A-Fa-f]{6}$")


@dataclass(frozen=True, slots=True)
class Tag:
    name: str
    # Background and text, "#rrggbb".
    color: str
    text: str


Colors = dict[str, tuple[str, str | None]]


def chosen_colors(client: PveClient) -> Colors:
    """The colours set for the whole datacenter: tag -> background, and text if given."""
    try:
        options = client.get("/cluster/options") or {}
    except ApiException as exc:
        if exc.code != "pve.forbidden":  # servers before 7.3 keep them from most accounts
            raise
        return {}
    style: Any = options.get("tag-style")
    chosen: Colors = {}
    for entry in str(style.get("color-map", "") if isinstance(style, dict) else "").split(";"):
        name, *colors = entry.split(":")
        if colors and all(_COLOR_RE.match(c) for c in colors):
            chosen[name] = f"#{colors[0]}", f"#{colors[1]}" if len(colors) > 1 else None
    return chosen


def _own_color(name: str) -> str:
    """The colour a tag has when none was set: worked out from its name, as the server does."""
    value = 0
    units = f"{name}prox".encode("utf-16-le")
    for i in range(0, len(units), 2):
        value = (int.from_bytes(units[i : i + 2], "little") + value * 31) & 0xFFFFFFFF
    parts = (value >> shift & 255 for shift in (0, 8, 16))
    return "#" + "".join(f"{round(part * 0.7 + 255 * 0.3):02x}" for part in parts)


def _readable_on(color: str) -> str:
    """Black or white, whichever stands out on this background."""
    red, green, blue = (int(color[i : i + 2], 16) / 255 for i in (1, 3, 5))
    light = 0.2126729 * red**2.4 + 0.7151522 * green**2.4 + 0.072175 * blue**2.4
    return "#ffffff" if 1 - light**0.65 >= abs(light**0.56 - 0.046) else "#000000"


def read_tags(text: str, chosen: Colors) -> tuple[Tag, ...]:
    found = []
    for name in filter(None, re.split(r"[;, ]+", text)):
        color, on_it = chosen.get(name) or (_own_color(name), None)
        found.append(Tag(name, color, on_it or _readable_on(color)))
    return tuple(found)
