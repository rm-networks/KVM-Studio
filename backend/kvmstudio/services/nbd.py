"""Reads and writes a disk served by qemu-nbd, and finds what changed in it.

Only the standard library, and nothing else of KVM Studio: this file is also run
as it is on a Proxmox VE server, which then works out by itself the digests of a
disk instead of sending it all (see pve.ssh.disk_digests).
"""

from __future__ import annotations

import contextlib
import hashlib
import socket
import struct
import sys
from collections.abc import Callable, Iterator

BLOCK = 1024 * 1024
_OPTION, _ANSWER = 0x49484156454F5054, 0x3E889045565A9
_REQUEST, _SIMPLE, _CHUNK = 0x25609513, 0x67446698, 0x668E33EF
_READ, _WRITE, _END, _FLUSH, _ZEROES, _STATUS = 0, 1, 2, 3, 6, 7
_EMPTY = 2  # of a part of the disk: reads as zeroes
# How much is asked at once about what is empty.
_SPAN = 1024 * BLOCK


class Lost(OSError):
    """The connection ended: what was asked may be asked again."""


class Disk:
    def __init__(self, connect: Callable[[], socket.socket]) -> None:
        self._sock = connect()
        self._cookie = 0
        self.size = 0
        try:
            self._greet()
        except BaseException:
            self._sock.close()
            raise

    def _take(self, count: int) -> bytes:
        data = bytearray(count)
        view, got = memoryview(data), 0
        while got < count:
            n = self._sock.recv_into(view[got:])
            if not n:
                raise Lost("the disk is not served any more")
            got += n
        return bytes(data)

    def _greet(self) -> None:
        if self._take(16) != b"NBDMAGICIHAVEOPT":
            raise OSError("not a disk")
        self._take(2)
        self._sock.sendall(struct.pack(">I", 3))
        self._option(8, b"")
        context = b"base:allocation"
        self._option(10, struct.pack(">III", 0, 1, len(context)) + context)
        self._option(7, struct.pack(">IH", 0, 0))
        if not self.size:
            raise OSError("the disk served has no size")

    def _option(self, option: int, data: bytes) -> None:
        self._sock.sendall(struct.pack(">QII", _OPTION, option, len(data)) + data)
        while True:
            _magic, _option, kind, length = struct.unpack(">QIII", self._take(20))
            body = self._take(length)
            if kind == 3 and body[:2] == b"\0\0":
                self.size = int(struct.unpack(">Q", body[2:10])[0])
            if kind == 1:
                return
            if kind >= 1 << 31:
                raise OSError(f"refused: {body.decode(errors='replace') or option}")

    def _ask(self, kind: int, at: int = 0, count: int = 0, data: bytes = b"") -> None:
        self._cookie += 1
        head = struct.pack(">IHHQQI", _REQUEST, 0, kind, self._cookie, at, count)
        self._sock.sendall(head + data)

    def _answers(self) -> Iterator[tuple[int, bytes]]:
        """The chunks of one answer: their kind and what they hold."""
        while True:
            (magic,) = struct.unpack(">I", self._take(4))
            if magic == _SIMPLE:
                error, _cookie = struct.unpack(">IQ", self._take(12))
                if error:
                    raise OSError(error, "the disk could not be read or written")
                return
            flags, kind, _cookie, length = struct.unpack(">HHQI", self._take(16))
            body = self._take(length)
            if kind >= 1 << 15:
                (error,) = struct.unpack(">I", body[:4])
                raise OSError(error, body[6:].decode(errors="replace") or "disk error")
            yield kind, body
            if flags & 1:
                return

    def read(self, at: int, count: int) -> bytes:
        self._ask(_READ, at, count)
        data = bytearray(count)
        for kind, body in self._answers():
            if kind == 1:
                (start,) = struct.unpack(">Q", body[:8])
                data[start - at : start - at + len(body) - 8] = body[8:]
        return bytes(data)

    def write(self, at: int, data: bytes) -> None:
        self._ask(_WRITE, at, len(data), data)
        for _ in self._answers():
            pass

    def clear(self, at: int, count: int) -> None:
        """Zeroes, which take no room where the storage can leave them out."""
        self._ask(_ZEROES, at, count)
        for _ in self._answers():
            pass

    def flush(self) -> None:
        self._ask(_FLUSH)
        for _ in self._answers():
            pass

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self._ask(_END)
        self._sock.close()

    def blocks(self) -> Iterator[tuple[int, bool]]:
        """Each block, and whether it may hold something."""
        at = 0
        while at < self.size:
            span = min(_SPAN, self.size - at)
            full: set[int] = set()
            end = at
            while end < at + span:
                self._ask(_STATUS, end, at + span - end)
                before = end
                for kind, body in self._answers():
                    if kind != 5:
                        continue
                    for i in range(4, len(body), 8):
                        length, flags = struct.unpack(">II", body[i : i + 8])
                        stop = min(end + length, at + span)
                        if not flags & _EMPTY:
                            full.update(range(end // BLOCK, (stop - 1) // BLOCK + 1))
                        end = stop
                if end == before:
                    raise OSError("the disk served does not say what it holds")
            for number in range(at // BLOCK, (at + span - 1) // BLOCK + 1):
                yield number, number in full
            at += span


def digest(data: bytes) -> str:
    """ "" for a block that holds nothing."""
    if data.count(0) == len(data):
        return ""
    return hashlib.blake2b(data, digest_size=16).hexdigest()


def digests(disk: Disk) -> Iterator[tuple[int, str]]:
    """Of each block of the disk."""
    for number, full in disk.blocks():
        at = number * BLOCK
        yield number, digest(disk.read(at, min(BLOCK, disk.size - at))) if full else ""


def at_socket(path: str, patience: float = 60) -> Callable[[], socket.socket]:
    def connect() -> socket.socket:
        made = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            made.settimeout(patience)
            made.connect(path)
        except BaseException:
            made.close()
            raise
        return made

    return connect


def main(path: str) -> None:
    """Run by a server, beside the disk: only a storage kept busy makes it wait."""
    import signal  # not whole on Windows, where this does not run

    for number, found in digests(Disk(at_socket(path, 600))):
        # Ends once nobody reads any more: a cut network is not told.
        signal.alarm(900)
        sys.stdout.write(f"{number} {found}\n")
    sys.stdout.write("end\n")


if __name__ == "__main__":
    main(sys.argv[1])
