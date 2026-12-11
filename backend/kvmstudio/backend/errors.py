"""Typed failures of a backend.

Each one carries a stable code that the interface translates (vm.bad_name,
libvirt.no_domain...) and a message for the person. The kind of failure,
the class, is what the core turns into an HTTP status: a backend never
deals with HTTP.

The codes are part of the HTTP API and never change with the backend: the
libvirt backend keeps raising "libvirt.no_domain" for a missing VM.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


class BackendError(Exception):
    """Something a backend could not do."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


class Invalid(BackendError):
    """The request itself is wrong: a bad name, a size out of range."""


class NotFound(BackendError):
    """The VM, network, disk or snapshot does not exist."""


class Conflict(BackendError):
    """Not now or not like this: the VM is running, the name is taken, a job holds it."""


class Denied(BackendError):
    """Refused for lack of rights, or by a rule protecting the host."""


class Unsupported(BackendError):
    """This backend, or this host, cannot do it at all."""


class Unavailable(BackendError):
    """A component it needs does not answer: the hypervisor, a privileged service."""


class Malformed(BackendError):
    """A component answered something unusable."""


class Rejected(BackendError):
    """A component turned the request down without saying why it is invalid."""


class TimedOut(BackendError):
    """A component did not answer in time."""


class Failed(BackendError):
    """It was tried and failed: a disk image that could not be written."""


# Errors of the hypervisor's own library that may still cross into the core
# while code moves behind the backend: each backend registers how its own
# exceptions read as typed errors, and the core never names them.
_NATIVE: list[tuple[type[Exception], Callable[[Any], BackendError]]] = []


def register_native(kind: type[Exception], translate: Callable[[Any], BackendError]) -> None:
    if all(k is not kind for k, _ in _NATIVE):
        _NATIVE.append((kind, translate))


def native_types() -> tuple[type[Exception], ...]:
    return tuple(k for k, _ in _NATIVE)


def from_native(exc: BaseException) -> BackendError | None:
    """The typed error for an exception of a backend's library, None if it is not one."""
    if isinstance(exc, BackendError):
        return exc
    for kind, translate in _NATIVE:
        if isinstance(exc, kind):
            return translate(exc)
    return None
