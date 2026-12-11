"""What a backend reports as it happens, for the live view of the interface.

The backend calls its subscriber from any thread; the core's event hub takes
it from there to the open sockets.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

VmEventKind = Literal[
    # The VM changed (started, stopped, defined, edited): read it again.
    "changed",
    # The VM no longer exists.
    "removed",
    # The guest rebooted itself (end of an installation, for instance).
    "rebooted",
]


@dataclass(frozen=True, slots=True)
class VmEvent:
    uuid: str
    kind: VmEventKind


class EventSink(Protocol):
    def vm_event(self, event: VmEvent) -> None:
        """A VM changed; called from any thread."""

    def connection_lost(self) -> None:
        """The link to the hypervisor broke; called from any thread."""
