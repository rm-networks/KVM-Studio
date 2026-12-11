"""When to warn that the VMs use more memory than the limit of the Preferences."""

from __future__ import annotations

from dataclasses import dataclass

KIB = 1024
# Seconds between two measures of the memory the VMs use.
CHECK_INTERVAL = 15
# Once warned, the total has to go this far below the limit to warn again.
REARM_RATIO = 0.95


@dataclass
class MemoryWatch:
    """Says when to warn: once over the limit, then again only after going back under it."""

    armed: bool = True
    limit: int | None = None

    def check(self, used: int, limit: int | None) -> bool:
        if limit != self.limit:
            self.limit = limit
            self.armed = True
        if limit is None:
            return False
        if self.armed and used > limit:
            self.armed = False
            return True
        if not self.armed and used < limit * REARM_RATIO:
            self.armed = True
        return False


def gib_to_bytes(gib: float) -> int:
    return int(gib * KIB**3)
