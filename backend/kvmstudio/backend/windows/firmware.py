"""UEFI variables of a new VM.

QEMU for Windows ships the UEFI firmware without the empty variable store
that goes with it, and the firmware refuses to start on a blank file. That
store is only three small headers, defined by the UEFI Platform
Initialization specification: they are written here.
"""

from __future__ import annotations

import struct
from uuid import UUID

SIZE = 0x84000
BLOCK = 0x1000
VARIABLES = 0x40000  # the variables, headers included
WORKING = 0x41000  # where the fault tolerant write area starts

_NVRAM_VOLUME = UUID("fff12b8d-7696-4c8b-a985-2747075b4f50")
_AUTHENTICATED_VARIABLES = UUID("aaf32c78-947b-439a-a180-2e144ec37792")
_WORKING_BLOCK = UUID("9e58292b-7c68-497d-a0ce-6500fd9f1b95")
_WORKING_BLOCK_CRC = 0x642CAF2C


def _volume_header() -> bytes:
    header = bytearray(16)  # zero vector
    header += _NVRAM_VOLUME.bytes_le
    header += struct.pack("<Q4s", SIZE, b"_FVH")
    # Attributes, header length, checksum (below), no extension, revision 2.
    header += struct.pack("<IHHHBB", 0x0004FEFF, 0x48, 0, 0, 0, 2)
    # One run of equal blocks, then the end of the block map.
    header += struct.pack("<IIII", SIZE // BLOCK, BLOCK, 0, 0)
    # The 16-bit words of the header add up to zero.
    total = sum(struct.unpack(f"<{len(header) // 2}H", header))
    struct.pack_into("<H", header, 50, -total & 0xFFFF)
    return bytes(header)


def blank_variables() -> bytes:
    """An empty variable store, as the firmware's own build makes it."""
    volume = _volume_header()
    # Formatted (0x5A) and healthy (0xFE).
    store = _AUTHENTICATED_VARIABLES.bytes_le + struct.pack(
        "<IBBHI", VARIABLES - len(volume), 0x5A, 0xFE, 0, 0
    )
    working = _WORKING_BLOCK.bytes_le + struct.pack(
        "<IB3sQ", _WORKING_BLOCK_CRC, 0xFE, b"\xff" * 3, BLOCK - 32
    )
    image = bytearray(b"\xff" * SIZE)
    image[: len(volume)] = volume
    image[len(volume) : len(volume) + len(store)] = store
    image[WORKING : WORKING + len(working)] = working
    return bytes(image)
