"""The Windows calls of the backend, all in this module (ctypes, no extra package)."""

from __future__ import annotations

import sys

if sys.platform != "win32":
    raise ImportError("this module only works on Windows")

import contextlib
import ctypes
import getpass
import ipaddress
import platform
import socket
import struct
import winreg
from ctypes import byref, wintypes
from pathlib import Path

from ...winapi import process, rows, table
from ..errors import Denied, Failed
from .system import Adapter

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_shell32 = ctypes.WinDLL("shell32", use_last_error=True)
_psapi = ctypes.WinDLL("psapi", use_last_error=True)
_iphlpapi = ctypes.WinDLL("iphlpapi")

_ERROR_CANCELLED = 1223
_REBOOT_REQUIRED = 3010
_AF_INET = 2
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_RUN_NAME = "kvm-studio"  # also in packaging/windows/kvm-studio.iss
_AF_INET6 = 23
_ERROR_BUFFER_OVERFLOW = 111
_ETHERNET, _WIFI = 6, 71
_NO_ADDRESSES = 0x2F  # none of the lists of addresses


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


class _Adapter(ctypes.Structure):
    """The start of IP_ADAPTER_ADDRESSES: the rest is not read."""


_Adapter._fields_ = [
    ("length", wintypes.ULONG),
    ("index", wintypes.DWORD),
    ("next", ctypes.POINTER(_Adapter)),
    ("name", ctypes.c_char_p),
    ("lists", ctypes.c_void_p * 4),
    ("dns_suffix", wintypes.LPCWSTR),
    ("description", wintypes.LPCWSTR),
    ("friendly_name", wintypes.LPCWSTR),
    ("mac", ctypes.c_ubyte * 8),
    ("mac_length", wintypes.ULONG),
    ("flags", wintypes.ULONG),
    ("mtu", wintypes.ULONG),
    ("type", wintypes.DWORD),
    ("status", ctypes.c_int),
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


_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
_psapi.GetProcessMemoryInfo.argtypes = [
    wintypes.HANDLE,
    ctypes.POINTER(_ProcessMemory),
    wintypes.DWORD,
]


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
        for row in rows(table("GetIpAddrTable", 0), 24):
            address, index, mask = struct.unpack_from("<4sI4s", row)
            interface = ipaddress.IPv4Interface(
                f"{ipaddress.IPv4Address(address)}/{ipaddress.IPv4Address(mask)}"
            )
            if not interface.is_loopback and not interface.is_unspecified:
                found.append((names.get(index, str(index)), interface))
        return found

    def adapters(self) -> list[Adapter]:
        usual = wintypes.DWORD()
        # Only asks which way the packets would go; nothing is sent.
        _iphlpapi.GetBestInterface(int.from_bytes(bytes([8, 8, 8, 8]), "little"), byref(usual))
        size = wintypes.ULONG(16 * 1024)
        while True:
            buffer = ctypes.create_string_buffer(size.value)
            code = _iphlpapi.GetAdaptersAddresses(0, _NO_ADDRESSES, None, buffer, byref(size))
            if code != _ERROR_BUFFER_OVERFLOW:
                break
        found: list[Adapter] = []
        item = ctypes.cast(buffer, ctypes.POINTER(_Adapter)) if code == 0 else None
        while item:
            a = item.contents
            if a.type in (_ETHERNET, _WIFI) and a.mac_length == 6:
                found.append(
                    Adapter(
                        id=a.name.decode(),
                        name=a.friendly_name,
                        description=a.description,
                        mac=bytes(a.mac[:6]),
                        wireless=a.type == _WIFI,
                        connected=a.status == 1,
                        default=a.index == usual.value,
                    )
                )
            item = a.next
        return found

    def listening_ports(self) -> dict[str, list[int]]:
        def ports(function: str, family: int, kind: int, size: int, offset: int) -> set[int]:
            found = rows(table(function, 0, family, kind, 0), size)
            return {struct.unpack_from("!H", row, offset)[0] for row in found}

        # Tables of listeners with their process: 3 for TCP, 1 for UDP.
        tcp = ports("GetExtendedTcpTable", _AF_INET, 3, 24, 8)
        tcp |= ports("GetExtendedTcpTable", _AF_INET6, 3, 56, 20)
        udp = ports("GetExtendedUdpTable", _AF_INET, 1, 12, 4)
        udp |= ports("GetExtendedUdpTable", _AF_INET6, 1, 28, 20)
        return {"tcp": sorted(tcp), "udp": sorted(udp)}

    def process_memory(self, pid: int) -> int:
        with process(pid) as handle:
            memory = _ProcessMemory()
            memory.size = ctypes.sizeof(memory)
            if handle:
                _psapi.GetProcessMemoryInfo(handle, ctypes.byref(memory), memory.size)
            return int(memory.working_set)

    def accelerator(self) -> str | None:
        try:
            platform_api = ctypes.WinDLL(str(system_program("WinHvPlatform.dll")))
        except OSError:
            return None  # the feature is not installed
        present = wintypes.BOOL()
        code = platform_api.WHvGetCapability(0, ctypes.byref(present), ctypes.sizeof(present), None)
        return "whpx" if code == 0 and present.value else None

    def start_with_session(self, wanted: bool) -> None:
        # The person's own key: no administrator, and it runs as them.
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
            if wanted:
                program = Path(sys.executable).with_name("pythonw.exe")
                command = f'"{program}" -m kvmstudio --autostart'
                winreg.SetValueEx(key, _RUN_NAME, 0, winreg.REG_SZ, command)
            else:
                with contextlib.suppress(FileNotFoundError):
                    winreg.DeleteValue(key, _RUN_NAME)

    def enable_hypervisor(self) -> None:
        code = run_as_administrator(
            system_program("dism.exe"),
            "/online /enable-feature /featurename:HypervisorPlatform /all /norestart /quiet",
        )
        if code not in (0, _REBOOT_REQUIRED):
            raise Failed("setup.failed", f"dism ended with {code:#x}")
