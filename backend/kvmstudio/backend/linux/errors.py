"""libvirt errors turned into the typed errors of the backend, codes unchanged."""

from __future__ import annotations

import errno
import functools
from collections.abc import Callable
from typing import Any, ParamSpec, TypeVar

import libvirt

from .. import errors as e
from ..common.causes import known_cause

P = ParamSpec("P")
T = TypeVar("T")

_KINDS: dict[int, tuple[type[e.BackendError], str]] = {
    libvirt.VIR_ERR_NO_CONNECT: (e.Unavailable, "libvirt.unreachable"),
    libvirt.VIR_ERR_AUTH_FAILED: (e.Denied, "libvirt.auth_failed"),
    libvirt.VIR_ERR_AUTH_CANCELLED: (e.Denied, "libvirt.auth_failed"),
    libvirt.VIR_ERR_AUTH_UNAVAILABLE: (e.Denied, "libvirt.auth_failed"),
    libvirt.VIR_ERR_OPERATION_DENIED: (e.Denied, "libvirt.denied"),
    libvirt.VIR_ERR_ACCESS_DENIED: (e.Denied, "libvirt.denied"),
    libvirt.VIR_ERR_NO_DOMAIN: (e.NotFound, "libvirt.no_domain"),
    libvirt.VIR_ERR_NO_DOMAIN_SNAPSHOT: (e.NotFound, "snapshot.not_found"),
    libvirt.VIR_ERR_NO_NETWORK: (e.NotFound, "libvirt.no_network"),
    libvirt.VIR_ERR_OPERATION_INVALID: (e.Conflict, "libvirt.invalid_state"),
    libvirt.VIR_ERR_NO_SUPPORT: (e.Unsupported, "libvirt.unsupported"),
    # "cannot acquire state change lock": another job (a snapshot) holds the VM.
    libvirt.VIR_ERR_OPERATION_TIMEOUT: (e.Conflict, "libvirt.busy"),
}

# Codes that cover many causes, told apart by the message.
_VAGUE = {
    libvirt.VIR_ERR_INTERNAL_ERROR,
    libvirt.VIR_ERR_SYSTEM_ERROR,
    libvirt.VIR_ERR_OPERATION_FAILED,
    libvirt.VIR_ERR_OPERATION_INVALID,
}


def kind_of(exc: libvirt.libvirtError) -> tuple[type[e.BackendError], str]:
    code = exc.get_error_code()
    if code is None:
        return e.Failed, "libvirt.error"
    # Any system call that fails has this code: a missing disk as well as a
    # service that does not answer. Only the second comes from the connection.
    if code == libvirt.VIR_ERR_SYSTEM_ERROR and exc.get_error_domain() == libvirt.VIR_FROM_RPC:
        denied = exc.get_int1() == errno.EACCES  # what the system call said
        return e.Unavailable, "libvirt.no_access" if denied else "libvirt.unreachable"
    if code in _VAGUE or code not in _KINDS:
        cause = known_cause(exc.get_error_message() or "")
        if cause:
            return e.Conflict, cause
    return _KINDS.get(code, (e.Failed, "libvirt.error"))


def translate(exc: libvirt.libvirtError) -> e.BackendError:
    """The typed error for a libvirt error, with the code the interface knows."""
    kind, name = kind_of(exc)
    try:
        message = exc.get_error_message()
    except AttributeError:  # an error built by hand, without libvirt's details
        message = None
    error = kind(name, message or str(exc))
    error.__cause__ = exc
    return error


e.register_native(libvirt.libvirtError, translate)


def translated(fn: Callable[P, T]) -> Callable[P, T]:
    """No libvirt error leaves a facet: each one becomes its typed error."""

    @functools.wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
        try:
            return fn(*args, **kwargs)
        except libvirt.libvirtError as exc:
            raise translate(exc) from exc

    return wrapper


def facet(cls: type[T]) -> type[T]:
    """Apply `translated` to every public method of a facet class."""
    for name, value in list(vars(cls).items()):
        if not name.startswith("_") and callable(value):
            setattr(cls, name, translated(value))
    return cls


def is_missing(exc: Any) -> bool:
    """A libvirt error saying the VM is gone."""
    return (
        isinstance(exc, libvirt.libvirtError) and exc.get_error_code() == libvirt.VIR_ERR_NO_DOMAIN
    )
