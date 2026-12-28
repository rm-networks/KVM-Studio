"""Sockets named by a file, which only the account that owns the folder can reach.

Windows has them since version 1803 and QEMU uses them, but Python does not
offer AF_UNIX there: the socket is connected through Winsock, then handed to
Python, which uses it as any other.
"""

from __future__ import annotations

import contextlib
import socket
import sys
from pathlib import Path

# sun_path of both systems, with its final zero.
MAX_PATH_BYTES = 108


def connect(path: Path, timeout: float | None = None) -> socket.socket:
    """A stream socket connected to path; OSError when nothing answers there."""
    name = str(path).encode()
    if len(name) >= MAX_PATH_BYTES:
        raise OSError(f"{path} is too long for a local socket")
    sock = _connect(name)
    sock.settimeout(timeout)
    return sock


def leave(sock: socket.socket) -> None:
    """Close a connection that another thread reads, and wake that thread.

    On Windows, shutdown does not wake it, and Python keeps the socket open as long as
    a file made from it is: the socket itself must be closed.
    """
    with contextlib.suppress(OSError):
        sock.shutdown(socket.SHUT_RDWR)
    handle = sock.detach()
    if handle != -1:
        with contextlib.suppress(OSError):
            socket.close(handle)


if sys.platform == "win32":
    import ctypes

    _AF_UNIX = 1
    _INVALID_SOCKET = ctypes.c_size_t(-1).value
    _winsock = ctypes.WinDLL("ws2_32", use_last_error=True)
    _winsock.socket.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int]
    _winsock.socket.restype = ctypes.c_size_t
    _winsock.connect.argtypes = [ctypes.c_size_t, ctypes.c_char_p, ctypes.c_int]
    _winsock.closesocket.argtypes = [ctypes.c_size_t]

    def _connect(name: bytes) -> socket.socket:
        handle = _winsock.socket(_AF_UNIX, socket.SOCK_STREAM, 0)
        if handle == _INVALID_SOCKET:
            raise ctypes.WinError(_winsock.WSAGetLastError())
        address = _AF_UNIX.to_bytes(2, "little") + name.ljust(MAX_PATH_BYTES, b"\0")
        if _winsock.connect(handle, address, len(address)) != 0:
            error = ctypes.WinError(_winsock.WSAGetLastError())
            _winsock.closesocket(handle)
            raise error
        return socket.socket(_AF_UNIX, socket.SOCK_STREAM, 0, fileno=handle)

else:

    def _connect(name: bytes) -> socket.socket:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.connect(name)
        except OSError:
            sock.close()
            raise
        return sock
