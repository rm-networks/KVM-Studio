"""The Windows calls the core and the backend share (ctypes, no extra package)."""

from __future__ import annotations

import sys

if sys.platform != "win32":
    raise ImportError("this module only works on Windows")

import contextlib
import ctypes
import os
import struct
import winreg
from collections.abc import Iterator
from ctypes import wintypes

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
_iphlpapi = ctypes.WinDLL("iphlpapi")
_shell32 = ctypes.WinDLL("shell32")

_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.GetCurrentProcess.restype = wintypes.HANDLE
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_advapi32.OpenProcessToken.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.HANDLE),
]
_advapi32.GetTokenInformation.argtypes = [
    wintypes.HANDLE,
    ctypes.c_int,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
]
_advapi32.GetLengthSid.argtypes = [ctypes.c_void_p]
_advapi32.GetLengthSid.restype = wintypes.DWORD

QUERY_LIMITED_INFORMATION = 0x1000
_SYNCHRONIZE = 0x100000
_ERROR_ACCESS_DENIED = 5
_ERROR_INSUFFICIENT_BUFFER = 122
_TOKEN_QUERY = 8
_TOKEN_USER = 1


def table(function: str, *arguments: int) -> bytes:
    """A table of iphlpapi, in a buffer of the size it asks for."""
    call = getattr(_iphlpapi, function)
    size = wintypes.DWORD(0)
    buffer = ctypes.create_string_buffer(1)
    for _ in range(5):  # it may grow between two calls
        code = call(buffer, ctypes.byref(size), *arguments)
        if code == 0:
            return buffer.raw
        if code != _ERROR_INSUFFICIENT_BUFFER:
            break
        buffer = ctypes.create_string_buffer(size.value)
    return b"\0\0\0\0"


def rows(data: bytes, size: int) -> list[bytes]:
    count = struct.unpack_from("<I", data)[0]
    return [data[4 + i * size : 4 + (i + 1) * size] for i in range(count)]


@contextlib.contextmanager
def process(pid: int) -> Iterator[int | None]:
    """A handle to ask a process about itself; None when it cannot be opened."""
    handle = _kernel32.OpenProcess(QUERY_LIMITED_INFORMATION, False, pid)
    try:
        yield handle
    finally:
        if handle:
            _kernel32.CloseHandle(handle)


def wait_process(pid: int, seconds: float) -> None:
    """Return once a process is gone, or after this delay."""
    handle = _kernel32.OpenProcess(_SYNCHRONIZE, False, pid)
    if handle:
        _kernel32.WaitForSingleObject(handle, int(seconds * 1000))
        _kernel32.CloseHandle(handle)


def _account(handle: int) -> bytes | None:
    """The identifier (SID) of the account a process runs as."""
    token = wintypes.HANDLE()
    if not _advapi32.OpenProcessToken(handle, _TOKEN_QUERY, ctypes.byref(token)):
        return None
    try:
        size = wintypes.DWORD()
        _advapi32.GetTokenInformation(token, _TOKEN_USER, None, 0, ctypes.byref(size))
        buffer = ctypes.create_string_buffer(size.value)
        if not _advapi32.GetTokenInformation(token, _TOKEN_USER, buffer, size, ctypes.byref(size)):
            return None
        sid = ctypes.c_void_p.from_buffer(buffer).value
        return ctypes.string_at(sid, _advapi32.GetLengthSid(sid)) if sid else None
    finally:
        _kernel32.CloseHandle(token)


def own_account() -> bytes:
    sid = _account(_kernel32.GetCurrentProcess())
    if sid is None:
        raise ctypes.WinError(ctypes.get_last_error())
    return sid


def account_of(pid: int) -> bytes | None:
    """The account of a process: b"" when Windows keeps it from us, so not ours;
    None when the process is gone."""
    with process(pid) as handle:
        if not handle:
            return b"" if ctypes.get_last_error() == _ERROR_ACCESS_DENIED else None
        return _account(handle) or b""


def connection_owner(client: tuple[bytes, int], server: tuple[bytes, int]) -> int | None:
    """The process holding the client's end of a TCP connection over IPv4."""
    # Connections with their process: state, local address and port, remote ones, pid.
    for row in rows(table("GetExtendedTcpTable", 0, 2, 4, 0), 24):
        _state, local, local_port, remote, remote_port, pid = struct.unpack("<I4sI4sII", row)
        ends = (
            (local, struct.unpack("!H", struct.pack("<I", local_port)[:2])[0]),
            (remote, struct.unpack("!H", struct.pack("<I", remote_port)[:2])[0]),
        )
        if ends == (client, server):
            return int(pid)
    return None


def set_application_id(name: str) -> None:
    """What the taskbar groups our windows under, instead of "Python"."""
    _shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(name))


def work_area() -> tuple[int, int]:
    """The width and height of the main screen, without the task bar."""
    area = wintypes.RECT()
    if not ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0):
        return sys.maxsize, sys.maxsize
    return area.right - area.left, area.bottom - area.top


class _JobLimits(ctypes.Structure):
    """JOBOBJECT_EXTENDED_LIMIT_INFORMATION, of which only the flags are used."""

    _fields_ = (
        ("process_time", ctypes.c_int64),
        ("job_time", ctypes.c_int64),
        ("flags", wintypes.DWORD),
        ("sizes", ctypes.c_size_t * 2),
        ("processes", wintypes.DWORD),
        ("affinity", ctypes.c_size_t),
        ("classes", wintypes.DWORD * 2),
        ("counters", ctypes.c_uint64 * 6),
        ("memory", ctypes.c_size_t * 4),
    )


_KILL_ON_CLOSE = 0x2000
_EXTENDED_LIMITS = 9
_SET_QUOTA_AND_TERMINATE = 0x101
_job: int | None = None


def end_with_us(pid: int) -> None:
    """Ends this program when we end, however that happens."""
    global _job
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    for name in ("CreateJobObjectW", "OpenProcess"):
        getattr(kernel, name).restype = wintypes.HANDLE
    if _job is None:
        # Never closed by us: Windows does it when we end, which ends what it holds.
        _job = kernel.CreateJobObjectW(None, None)
        limits = _JobLimits(flags=_KILL_ON_CLOSE)
        kernel.SetInformationJobObject(
            wintypes.HANDLE(_job), _EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)
        )
    process = kernel.OpenProcess(_SET_QUOTA_AND_TERMINATE, False, pid)
    if process:
        kernel.AssignProcessToJobObject(wintypes.HANDLE(_job), wintypes.HANDLE(process))
        kernel.CloseHandle(wintypes.HANDLE(process))


def graphics_cards() -> list[str]:
    """The names of the cards that drive a screen."""

    class Device(ctypes.Structure):
        _fields_ = (
            ("size", wintypes.DWORD),
            ("name", wintypes.WCHAR * 32),
            ("text", wintypes.WCHAR * 128),
            ("flags", wintypes.DWORD),
            ("id", wintypes.WCHAR * 128),
            ("key", wintypes.WCHAR * 128),
        )

    found, number = [], 0
    device = Device(size=ctypes.sizeof(Device))
    while ctypes.windll.user32.EnumDisplayDevicesW(None, number, ctypes.byref(device), 0):
        found.append(device.text)
        number += 1
    return found


def dark_theme() -> bool:
    """Whether applications are asked to be dark."""
    path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return bool(winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0)
    except OSError:
        return False


_ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_DARK_TITLE_BAR = 20  # DWMWA_USE_IMMERSIVE_DARK_MODE
_DARK_TITLE_BAR_BEFORE_2004 = 19
_WM_NCACTIVATE = 0x86


def set_title_bars(dark: bool) -> int:
    """The title bars of our windows, dark or light; how many took it."""
    user32, dwm = ctypes.windll.user32, ctypes.windll.dwmapi
    value, windows = wintypes.BOOL(dark), []

    def each(window: int, _: int) -> bool:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(window), ctypes.byref(pid))
        if pid.value == os.getpid() and user32.IsWindowVisible(wintypes.HWND(window)):
            windows.append(window)
        return True

    user32.EnumWindows(_ENUM(each), 0)
    done = 0
    for number in windows:
        window = wintypes.HWND(number)
        for attribute in (_DARK_TITLE_BAR, _DARK_TITLE_BAR_BEFORE_2004):
            if dwm.DwmSetWindowAttribute(window, attribute, ctypes.byref(value), 4) == 0:
                done += 1
                break
        # Windows 10 only draws it again when the window gains or loses the focus.
        active = user32.GetForegroundWindow() == number
        user32.PostMessageW(window, _WM_NCACTIVATE, not active, 0)
        user32.PostMessageW(window, _WM_NCACTIVATE, active, 0)
    return done


class _Credential(ctypes.Structure):
    _fields_ = (
        ("flags", wintypes.DWORD),
        ("type", wintypes.DWORD),
        ("target", wintypes.LPWSTR),
        ("comment", wintypes.LPWSTR),
        ("written", wintypes.FILETIME),
        ("size", wintypes.DWORD),
        ("blob", ctypes.c_void_p),
        ("persist", wintypes.DWORD),
        ("attribute_count", wintypes.DWORD),
        ("attributes", ctypes.c_void_p),
        ("alias", wintypes.LPWSTR),
        ("user", wintypes.LPWSTR),
    )


_CRED_GENERIC = 1
_CRED_THIS_COMPUTER = 2
_ERROR_NOT_FOUND = 1168
_advapi32.CredWriteW.argtypes = [ctypes.POINTER(_Credential), wintypes.DWORD]
_advapi32.CredReadW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.POINTER(ctypes.POINTER(_Credential)),
]
_advapi32.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
_advapi32.CredFree.argtypes = [ctypes.c_void_p]


def credential_write(target: str, secret: bytes) -> None:
    """Keep a secret in the Credential Manager of the account."""
    blob = ctypes.create_string_buffer(secret, len(secret))
    credential = _Credential(
        type=_CRED_GENERIC,
        target=target,
        size=len(secret),
        blob=ctypes.cast(blob, ctypes.c_void_p),
        persist=_CRED_THIS_COMPUTER,
        user="",
    )
    if not _advapi32.CredWriteW(ctypes.byref(credential), 0):
        raise ctypes.WinError(ctypes.get_last_error())


def credential_read(target: str) -> bytes | None:
    found = ctypes.POINTER(_Credential)()
    if not _advapi32.CredReadW(target, _CRED_GENERIC, 0, ctypes.byref(found)):
        error = ctypes.get_last_error()
        if error == _ERROR_NOT_FOUND:
            return None
        raise ctypes.WinError(error)
    try:
        return ctypes.string_at(found.contents.blob, found.contents.size)
    finally:
        _advapi32.CredFree(found)


def credential_erase(target: str) -> None:
    _advapi32.CredDeleteW(target, _CRED_GENERIC, 0)
