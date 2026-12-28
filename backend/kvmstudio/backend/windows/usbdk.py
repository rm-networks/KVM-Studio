"""The USB devices of a Windows computer, and what Windows does with them.

Windows lets no program take a device away from its driver. UsbDk, which the
person installs, does it for QEMU: this module only lists what UsbDk sees, with
the names and the drives Windows gives, and closes the drives of a device
before a virtual machine takes it.
"""

from __future__ import annotations

import sys

if sys.platform != "win32":
    raise ImportError("this module only works on Windows")

import contextlib
import ctypes
import string
import uuid
import winreg
from collections.abc import Iterator
from ctypes import byref, sizeof, wintypes

from ..errors import Conflict, Failed, Unsupported
from .usb import HostUsb
from .win32 import system_program

_cfgmgr32 = ctypes.WinDLL("cfgmgr32")
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.CreateFileW.restype = wintypes.HANDLE
_kernel32.CreateFileW.argtypes = [
    wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
    wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
]  # fmt: skip
_kernel32.DeviceIoControl.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
    ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
]  # fmt: skip
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

_INVALID = wintypes.HANDLE(-1).value
_READ_WRITE = 0xC0000000
_SHARED = 3
_EXISTING = 3
_REMOVABLE, _FIXED = 2, 3
_DEVICE_NUMBER = 0x2D1080  # IOCTL_STORAGE_GET_DEVICE_NUMBER
_GEOMETRY = 0x700A0  # IOCTL_DISK_GET_DRIVE_GEOMETRY_EX
_LOCK, _DISMOUNT = 0x90018, 0x90020
_DISK = 7  # FILE_DEVICE_DISK
_PHANTOM = 1  # a device Windows knows and does not see now
_HUB = 9
_INPUT = {"HIDClass", "Keyboard", "Mouse"}
_NET_CLASS = r"SYSTEM\CurrentControlSet\Control\Class"


class _Key(ctypes.Structure):
    _fields_ = [("format", ctypes.c_ubyte * 16), ("number", wintypes.ULONG)]


def _key(guid: str, number: int) -> _Key:
    return _Key((ctypes.c_ubyte * 16)(*uuid.UUID(guid).bytes_le), number)


_DEVICE = "a45c254e-df1c-4efd-8020-67d146a850e0"
_DESCRIPTION, _CLASS = _key(_DEVICE, 2), _key(_DEVICE, 9)
_DRIVER, _FRIENDLY = _key(_DEVICE, 11), _key(_DEVICE, 14)
# What the device says of itself, which Windows does not show anywhere.
_REPORTED = _key("540b947e-8b40-45bc-a8a2-6a0b894cbda2", 4)
_DISK_INTERFACE = (ctypes.c_ubyte * 16)(*uuid.UUID("53f56307-b6bf-11d0-94f2-00a0c91efb8b").bytes_le)


class _Descriptor(ctypes.Structure):
    """USB_DEVICE_DESCRIPTOR."""

    _pack_ = 1
    _layout_ = "ms"
    _fields_ = [
        ("length", ctypes.c_ubyte),
        ("type", ctypes.c_ubyte),
        ("usb", ctypes.c_ushort),
        ("device_class", ctypes.c_ubyte),
        ("subclass", ctypes.c_ubyte),
        ("protocol", ctypes.c_ubyte),
        ("packet", ctypes.c_ubyte),
        ("vendor", ctypes.c_ushort),
        ("product", ctypes.c_ushort),
        ("release", ctypes.c_ushort),
        ("strings", ctypes.c_ubyte * 3),
        ("configurations", ctypes.c_ubyte),
    ]


class _Info(ctypes.Structure):
    """USB_DK_DEVICE_INFO."""

    _fields_ = [
        ("device", ctypes.c_wchar * 200),
        ("instance", ctypes.c_wchar * 200),
        ("filter", ctypes.c_uint64),
        ("port", ctypes.c_uint64),
        ("speed", ctypes.c_uint64),
        ("descriptor", _Descriptor),
    ]


class _DeviceNumber(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("number", wintypes.DWORD),
        ("partition", wintypes.DWORD),
    ]


def available() -> None:
    """Raise what the person has to install, when it is missing."""
    _library()


def _library() -> ctypes.CDLL:
    try:
        # Its installer puts it there; a file of that name found elsewhere is not it.
        library = ctypes.CDLL(str(system_program("UsbDkHelper.dll")))
    except OSError as exc:
        raise Unsupported("usb.needs_usbdk", "UsbDk is not installed") from exc
    library.UsbDk_GetDevicesList.argtypes = [
        ctypes.POINTER(ctypes.POINTER(_Info)),
        ctypes.POINTER(wintypes.ULONG),
    ]
    library.UsbDk_ReleaseDevicesList.argtypes = [ctypes.POINTER(_Info)]
    library.UsbDk_ReleaseDevicesList.restype = None
    return library


def _located(device: str) -> int | None:
    node = wintypes.DWORD()
    for flags in (0, _PHANTOM):
        if _cfgmgr32.CM_Locate_DevNodeW(byref(node), device, flags) == 0:
            return node.value
    return None


def _property(node: int, key: _Key) -> str:
    kind, buffer = wintypes.ULONG(), ctypes.create_unicode_buffer(1024)
    size = wintypes.ULONG(sizeof(buffer))
    code = _cfgmgr32.CM_Get_DevNode_PropertyW(node, byref(key), byref(kind), buffer, byref(size), 0)
    return buffer.value.strip() if code == 0 else ""


def _below(node: int) -> Iterator[int]:
    """The devices Windows made of this one: a disk, a keyboard, a network card..."""
    child = wintypes.DWORD()
    code = _cfgmgr32.CM_Get_Child(byref(child), node, 0)
    while code == 0:
        yield child.value
        yield from _below(child.value)
        code = _cfgmgr32.CM_Get_Sibling(byref(child), child.value, 0)


@contextlib.contextmanager
def _opened(path: str, access: int = 0) -> Iterator[int | None]:
    """Without access, a file only answers questions: that takes no right."""
    handle = _kernel32.CreateFileW(path, access, _SHARED, None, _EXISTING, 0, None)
    try:
        yield None if handle == _INVALID else handle
    finally:
        if handle != _INVALID:
            _kernel32.CloseHandle(handle)


def _ask(handle: int, code: int, answer: ctypes.Structure | ctypes.Array[ctypes.c_char]) -> bool:
    got = wintypes.DWORD()
    return bool(
        _kernel32.DeviceIoControl(
            handle, code, None, 0, byref(answer), sizeof(answer), byref(got), None
        )
    )


def _disk_number(path: str) -> int | None:
    with _opened(path) as handle:
        found = _DeviceNumber()
        if handle and _ask(handle, _DEVICE_NUMBER, found) and found.type == _DISK:
            return int(found.number)
    return None


def _disk_size(path: str) -> int:
    with _opened(path) as handle:
        geometry = ctypes.create_string_buffer(256)
        if handle and _ask(handle, _GEOMETRY, geometry):
            return int.from_bytes(geometry.raw[24:32], "little")
    return 0


def _disk_path(node: int) -> str:
    device = ctypes.create_unicode_buffer(400)
    paths = ctypes.create_unicode_buffer(1024)
    if _cfgmgr32.CM_Get_Device_IDW(node, device, len(device), 0) == 0:
        _cfgmgr32.CM_Get_Device_Interface_ListW(
            byref(_DISK_INTERFACE), device, paths, len(paths), 0
        )
    return paths.value


def _letters() -> dict[int, list[str]]:
    """The drives of each disk."""
    found: dict[int, list[str]] = {}
    present = _kernel32.GetLogicalDrives()
    for bit, letter in enumerate(string.ascii_uppercase):
        if not present >> bit & 1:
            continue
        if _kernel32.GetDriveTypeW(f"{letter}:\\") not in (_REMOVABLE, _FIXED):
            continue
        number = _disk_number(f"\\\\.\\{letter}:")
        if number is not None:
            found.setdefault(number, []).append(f"{letter}:")
    return found


def _card(node: int) -> str:
    """The identifier of a network card, as the list of adapters has it."""
    with (
        contextlib.suppress(OSError),
        winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, f"{_NET_CLASS}\\{_property(node, _DRIVER)}"
        ) as key,
    ):
        return str(winreg.QueryValueEx(key, "NetCfgInstanceId")[0])
    return ""


class UsbDk:
    def devices(self) -> list[HostUsb]:
        library = _library()
        array, count = ctypes.POINTER(_Info)(), wintypes.ULONG()
        if not library.UsbDk_GetDevicesList(byref(array), byref(count)):
            raise Failed("usb.usbdk_failed", "UsbDk does not answer: restart Windows")
        try:
            letters = _letters()
            infos = [array[i] for i in range(count.value)]
            return [_read(i, letters) for i in infos if i.descriptor.device_class != _HUB]
        finally:
            library.UsbDk_ReleaseDevicesList(array)

    @contextlib.contextmanager
    def closed(self, drives: list[str]) -> Iterator[None]:
        """Drives taken from Windows with nothing left to write, while a VM takes the device."""
        with contextlib.ExitStack() as held:
            for drive in drives:
                handle = held.enter_context(_opened(f"\\\\.\\{drive}", _READ_WRITE))
                nothing = ctypes.create_string_buffer(8)
                if not handle or not _ask(handle, _LOCK, nothing):
                    raise Conflict("usb.drive_open", drive)
                _ask(handle, _DISMOUNT, nothing)
            yield


def _read(info: _Info, letters: dict[int, list[str]]) -> HostUsb:
    vendor, product = info.descriptor.vendor, info.descriptor.product
    device = HostUsb(
        # As the libusb of QEMU counts them.
        bus=info.filter & 0xFF,
        address=(info.port + 1) & 0xFF,
        vendor=vendor,
        product=product,
        name=f"{vendor:04x}:{product:04x}",
    )
    node = _located(f"{info.device}\\{info.instance}")
    if node is None:
        return device
    device.name = (
        _property(node, _REPORTED)
        or _property(node, _FRIENDLY)
        or _property(node, _DESCRIPTION)
        or device.name
    )
    for part in (node, *_below(node)):
        kind = _property(part, _CLASS)
        if kind in _INPUT:
            device.is_input = True
        elif kind == "DiskDrive" and (path := _disk_path(part)):
            device.name = _property(part, _FRIENDLY) or device.name
            device.size += _disk_size(path)
            number = _disk_number(path)
            device.drives += letters.get(number, []) if number is not None else []
        elif kind == "Net" and (card := _card(part)):
            device.cards.append(card)
    return device
