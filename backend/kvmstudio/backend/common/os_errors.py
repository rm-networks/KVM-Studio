"""Failures of the system of this computer, with the code the interface has a text for.

A disk that is full, a file one may not read: Python raises OSError for all of
them, with the number of the cause.
"""

from __future__ import annotations

import errno
import subprocess

from ..errors import (
    BackendError,
    Conflict,
    Denied,
    Failed,
    NotFound,
    TimedOut,
    Unavailable,
    register_native,
)

_KINDS: dict[int, tuple[type[BackendError], str]] = {
    errno.ENOSPC: (Conflict, "host.no_space"),
    errno.EDQUOT: (Conflict, "host.no_space"),
    errno.ENOMEM: (Conflict, "host.no_memory"),
    errno.EACCES: (Denied, "host.denied"),
    errno.EPERM: (Denied, "host.denied"),
    errno.EROFS: (Denied, "host.read_only"),
    errno.ENOENT: (NotFound, "host.missing"),
    errno.EIO: (Failed, "host.disk_error"),
    errno.ESTALE: (Unavailable, "host.share_lost"),
    errno.ENODEV: (Unavailable, "host.share_lost"),
    errno.EMFILE: (Conflict, "host.too_many_files"),
    errno.ENFILE: (Conflict, "host.too_many_files"),
    errno.EADDRINUSE: (Conflict, "host.port_in_use"),
    errno.EFBIG: (Conflict, "host.file_too_big"),
    errno.ENAMETOOLONG: (Conflict, "host.name_too_long"),
    errno.EBUSY: (Conflict, "host.file_busy"),
    errno.ETXTBSY: (Conflict, "host.file_busy"),
}

# What Windows calls them, where Python only says "invalid argument" or less.
_WINDOWS = {
    19: errno.EROFS,
    23: errno.EIO,
    32: errno.EBUSY,
    33: errno.EBUSY,
    39: errno.ENOSPC,
    112: errno.ENOSPC,
    206: errno.ENAMETOOLONG,
    1117: errno.EIO,
}


def translate(exc: OSError) -> BackendError:
    number = _WINDOWS.get(getattr(exc, "winerror", None) or 0, exc.errno or 0)
    kind, code = _KINDS.get(number, (Failed, "host.failed"))
    error = kind(code, str(exc))
    error.__cause__ = exc
    return error


def _too_slow(exc: subprocess.TimeoutExpired) -> BackendError:
    program = exc.cmd if isinstance(exc.cmd, str) else exc.cmd[0]
    return TimedOut("host.too_slow", f"{program}: no answer after {exc.timeout:g} s")


def register() -> None:
    """From then on, one that nothing caught is told in words."""
    register_native(OSError, translate)
    register_native(subprocess.TimeoutExpired, _too_slow)
