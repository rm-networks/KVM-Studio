"""The Windows calls of the backend, all in this module (ctypes, no extra package)."""

from __future__ import annotations

import sys

if sys.platform != "win32":
    raise ImportError("this module only works on Windows")

import ctypes
import getpass
import ipaddress
import platform
import socket
import struct
from ctypes import wintypes
from pathlib import Path

from ..errors import Denied, Failed

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_iphlpapi = ctypes.WinDLL("iphlpapi")
_shell32 = ctypes.WinDLL("shell32", use_last_error=True)
_psapi = ctypes.WinDLL("psapi", use_last_error=True)

_ERROR_INSUFFICIENT_BUFFER = 122
_ERROR_CANCELLED = 1223
_REBOOT_REQUIRED = 3010
_AF_INET = 2
_AF_INET6 = 23


class _MemoryStatus(ctypes.Structure):
    _fields_ = [
        ("length", wintypes.DWORD),
        ("load", wintypes.DWORD),
        ("total", ctypes.c_ulonglong),
        ("available", ctypes.c_ulonglong),
        ("others", ctypes.c_ulonglong * 5),
    ]


class _ProcessMemory(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("faults", wintypes.DWORD),
        ("peak_working_set", ctypes.c_size_t),
        ("working_set", ctypes.c_size_t),
        ("others", ctypes.c_size_t * 6),
    ]


class _ShellExecute(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("mask", ctypes.c_ulong),
        ("window", wintypes.HWND),
        ("verb", wintypes.LPCWSTR),
        ("file", wintypes.LPCWSTR),
        ("parameters", wintypes.LPCWSTR),
        ("directory", wintypes.LPCWSTR),
        ("show", ctypes.c_int),
        ("instance", wintypes.HINSTANCE),
        ("id_list", ctypes.c_void_p),
        ("class_name", wintypes.LPCWSTR),
        ("class_key", wintypes.HKEY),
        ("hotkey", wintypes.DWORD),
        ("icon", wintypes.HANDLE),
        ("process", wintypes.HANDLE),
    ]


_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
_psapi.GetProcessMemoryInfo.argtypes = [
    wintypes.HANDLE,
    ctypes.POINTER(_ProcessMemory),
    wintypes.DWORD,
]


def _table(function: str, *arguments: int) -> bytes:
    """A table of iphlpapi, in a buffer of the size it asks for."""
    call = getattr(_iphlpapi, function)
    size = wintypes.DWORD(0)
    buffer = ctypes.create_string_buffer(0)
    for _ in range(5):  # it may grow between two calls
        code = call(buffer, ctypes.byref(size), *arguments)
        if code == 0:
            return buffer.raw
        if code != _ERROR_INSUFFICIENT_BUFFER:
            break
        buffer = ctypes.create_string_buffer(size.value)
    return b"\0\0\0\0"


def _rows(data: bytes, size: int) -> list[bytes]:
    count = struct.unpack_from("<I", data)[0]
    return [data[4 + i * size : 4 + (i + 1) * size] for i in range(count)]


def run_as_administrator(program: Path, parameters: str) -> int:
    """Run a program after Windows asked for an administrator; its exit code."""
    info = _ShellExecute()
    info.size = ctypes.sizeof(info)
    info.mask = 0x40  # keep the process handle
    info.verb, info.file, info.parameters = "runas", str(program), parameters
    if not _shell32.ShellExecuteExW(ctypes.byref(info)):
        error = ctypes.get_last_error()
        if error == _ERROR_CANCELLED:
            raise Denied("helper.not_authorized", "The administrator's agreement was not given")
        raise Failed("setup.failed", str(ctypes.WinError(error)))
    try:
        _kernel32.WaitForSingleObject(info.process, 0xFFFFFFFF)
        code = wintypes.DWORD()
        _kernel32.GetExitCodeProcess(info.process, ctypes.byref(code))
        return code.value
    finally:
        _kernel32.CloseHandle(info.process)


def system_program(name: str) -> Path:
    """A program of Windows itself, never one of the same name found elsewhere."""
    buffer = ctypes.create_unicode_buffer(260)
    # Asked of Windows: an environment variable could lead elsewhere.
    _kernel32.GetSystemDirectoryW(buffer, len(buffer))
    return Path(buffer.value) / name


class Win32System:
    def account(self) -> str:
        return getpass.getuser()

    def release(self) -> str:
        build = sys.getwindowsversion().build
        return f"Windows {'11' if build >= 22000 else platform.release()} (build {build})"

    def cpu_times(self) -> tuple[int, int]:
        idle, kernel, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        _kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
        ticks = [(t.dwHighDateTime << 32) + t.dwLowDateTime for t in (idle, kernel, user)]
        total = ticks[1] + ticks[2]  # the idle time is in the kernel's
        return total - ticks[0], total

    def memory(self) -> tuple[int, int]:
        status = _MemoryStatus()
        status.length = ctypes.sizeof(status)
        _kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
        return status.total - status.available, status.total

    def addresses(self) -> list[tuple[str, ipaddress.IPv4Interface]]:
        names = dict(socket.if_nameindex())
        found = []
        for row in _rows(_table("GetIpAddrTable", 0), 24):
            address, index, mask = struct.unpack_from("<4sI4s", row)
            interface = ipaddress.IPv4Interface(
                f"{ipaddress.IPv4Address(address)}/{ipaddress.IPv4Address(mask)}"
            )
            if not interface.is_loopback and not interface.is_unspecified:
                found.append((names.get(index, str(index)), interface))
        return found

    def listening_ports(self) -> dict[str, list[int]]:
        def ports(function: str, family: int, table: int, size: int, offset: int) -> set[int]:
            rows = _rows(_table(function, 0, family, table, 0), size)
            return {struct.unpack_from("!H", row, offset)[0] for row in rows}

        # Tables of listeners with their process: 3 for TCP, 1 for UDP.
        tcp = ports("GetExtendedTcpTable", _AF_INET, 3, 24, 8)
        tcp |= ports("GetExtendedTcpTable", _AF_INET6, 3, 56, 20)
        udp = ports("GetExtendedUdpTable", _AF_INET, 1, 12, 4)
        udp |= ports("GetExtendedUdpTable", _AF_INET6, 1, 28, 20)
        return {"tcp": sorted(tcp), "udp": sorted(udp)}

    def process_memory(self, pid: int) -> int:
        handle = _kernel32.OpenProcess(0x1000, False, pid)  # query limited information
        if not handle:
            return 0
        try:
            memory = _ProcessMemory()
            memory.size = ctypes.sizeof(memory)
            _psapi.GetProcessMemoryInfo(handle, ctypes.byref(memory), memory.size)
            return int(memory.working_set)
        finally:
            _kernel32.CloseHandle(handle)

    def accelerator(self) -> str | None:
        try:
            platform_api = ctypes.WinDLL(str(system_program("WinHvPlatform.dll")))
        except OSError:
            return None  # the feature is not installed
        present = wintypes.BOOL()
        code = platform_api.WHvGetCapability(0, ctypes.byref(present), ctypes.sizeof(present), None)
        return "whpx" if code == 0 and present.value else None

    def enable_hypervisor(self) -> None:
        code = run_as_administrator(
            system_program("dism.exe"),
            "/online /enable-feature /featurename:HypervisorPlatform /all /norestart /quiet",
        )
        if code not in (0, _REBOOT_REQUIRED):
            raise Failed("setup.failed", f"dism ended with {code:#x}")
