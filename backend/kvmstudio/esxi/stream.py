"""The disk an ESXi server sends: a VMDK made to be read from one end to the other.

After a header come the pieces of the disk that hold something, each with its
place and compressed. A stream that was cut cannot be opened by QEMU, whose
table of places comes last, nor asked for again from the middle: what came is
unpacked here, and the rest is read elsewhere.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

SECTOR = 512
_MARK = struct.Struct("<QI")


def unpack(stream: Path, raw: Path, size: int) -> int:
    """Write what came of a disk of this size to raw; the first byte that is missing."""
    end = 0
    with stream.open("rb") as came, raw.open("wb") as out:
        out.truncate(size)
        head = came.read(SECTOR)
        if len(head) < SECTOR or not head.startswith(b"KDMV"):
            return 0
        grain = struct.unpack_from("<Q", head, 20)[0] * SECTOR
        at = struct.unpack_from("<Q", head, 64)[0] * SECTOR
        while True:
            came.seek(at)
            mark = came.read(_MARK.size)
            if len(mark) < _MARK.size:
                return end
            place, length = _MARK.unpack(mark)
            if not length:  # a table: place is its size, 0 at the end of the stream
                if not place:
                    return end
                at += (1 + place) * SECTOR
                continue
            data = came.read(length)
            if len(data) < length:
                return end
            out.seek(place * SECTOR)
            out.write(zlib.decompress(data)[: max(0, size - place * SECTOR)])
            end = min(size, place * SECTOR + grain)
            at += -(-(_MARK.size + length) // SECTOR) * SECTOR
