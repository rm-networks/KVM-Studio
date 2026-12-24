"""The ping of the system, the same words for each."""

from __future__ import annotations

import re
import subprocess
import sys

from ..errors import Unsupported
from .qemu_img import NO_WINDOW

COUNT, WAIT_S = 2, 2
# "time=0.42 ms", "temps<1ms": the words and spaces follow the language of the system.
_TIME = re.compile(r"[=<]\s?(\d+(?:[.,]\d+)?)\s?ms", re.IGNORECASE)


def ping(program: str | None, address: str) -> float | None:
    """The time an address takes to answer, in ms; None when it does not."""
    if program is None:
        raise Unsupported("net.no_ping", "ping is not installed")
    if sys.platform == "win32":
        options = ["-4", "-n", str(COUNT), "-w", str(WAIT_S * 1000)]
    else:
        options = ["-4", "-n", "-c", str(COUNT), "-W", str(WAIT_S)]
    try:
        done = subprocess.run(  # noqa: S603
            [program, *options, address],
            capture_output=True,
            timeout=COUNT * (WAIT_S + 1) + 2,
            check=False,
            creationflags=NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        return None
    except OSError as exc:
        raise Unsupported("net.no_ping", str(exc)) from exc
    said = done.stdout.decode(errors="replace")
    # Windows ends well when a router says that nobody is there; only an answer has a TTL.
    if done.returncode != 0 or "ttl=" not in said.lower():
        return None
    found = _TIME.search(said)
    return float(found.group(1).replace(",", ".")) if found else 0.0
