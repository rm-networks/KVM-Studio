"""Files only the account running KVM Studio may read: hashes, server lists, keys."""

from __future__ import annotations

import os
from pathlib import Path

# On Windows the profile's folder gives its files the rights: the person, the
# system and the administrators. These flags do not exist there.
_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
_BINARY = getattr(os, "O_BINARY", 0)


def write_private(path: Path, data: bytes) -> None:
    """Replace path in one step, never through a link left in its place."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".tmp")
    fd = os.open(partial, _FLAGS | _BINARY, 0o600)
    with os.fdopen(fd, "wb") as out:
        out.write(data)
    os.replace(partial, path)
