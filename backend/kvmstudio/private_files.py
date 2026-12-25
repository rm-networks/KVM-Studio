"""Files only the account running KVM Studio may read: settings, hashes, server lists, keys."""

from __future__ import annotations

import contextlib
import errno
import os
import sys
import threading
from pathlib import Path

# On Windows the profile's folder gives its files the rights: the person, the
# system and the administrators. These flags do not exist there.
_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
_BINARY = getattr(os, "O_BINARY", 0)
# What a file system that has no such request answers: a share seen through the desktop.
_NOT_THERE = {errno.EINVAL, errno.ENOTSUP, errno.ENOSYS}
# Two threads would write in the same file on its way.
_lock = threading.Lock()


def write_private(path: Path, data: bytes) -> None:
    """Replace path in one step, never through a link left in its place.

    A power cut leaves the former content or the new one: the data is on the
    disk before it takes the name.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".tmp")
    with _lock:
        try:
            fd = os.open(partial, _FLAGS | _BINARY, 0o600)
            with os.fdopen(fd, "wb") as out:
                out.write(data)
                out.flush()
                os.fsync(out.fileno())
            os.replace(partial, path)
        except OSError:  # a full disk: what was there stays
            with contextlib.suppress(OSError):
                partial.unlink()
            raise
    sync_folder(path.parent)


def sync_file(path: Path) -> None:
    """Wait until what was written in this file is on the disk."""
    # Windows only flushes a file that is open for writing.
    fd = os.open(path, os.O_RDWR | _BINARY)
    try:
        os.fsync(fd)
    except OSError as exc:
        if exc.errno not in _NOT_THERE:
            raise
    finally:
        os.close(fd)


def sync_folder(folder: Path) -> None:
    """The same for the names in a folder, where the system knows how."""
    if sys.platform == "win32":
        return
    with contextlib.suppress(OSError):  # some network shares refuse it
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
