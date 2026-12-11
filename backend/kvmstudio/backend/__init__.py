"""The common layer between KVM Studio and a hypervisor.

The core (the HTTP API, the library rules, the console relay) speaks to a
`Backend` only: it never imports libvirt, never reads or writes a libvirt
XML, never runs qemu-img and never calls the privileged helper. A backend
implements the operations, and says what it can do through its
`Capabilities`. The only backend shipped is `backend.linux` (QEMU/KVM
through libvirt).
"""

from .capabilities import Capabilities
from .errors import (
    BackendError,
    Conflict,
    Denied,
    Failed,
    Invalid,
    Malformed,
    NotFound,
    Rejected,
    TimedOut,
    Unavailable,
    Unsupported,
)
from .protocol import Backend

__all__ = [
    "Backend",
    "BackendError",
    "Capabilities",
    "Conflict",
    "Denied",
    "Failed",
    "Invalid",
    "Malformed",
    "NotFound",
    "Rejected",
    "TimedOut",
    "Unavailable",
    "Unsupported",
]
