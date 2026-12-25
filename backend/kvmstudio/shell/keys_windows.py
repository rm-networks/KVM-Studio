"""The keys Windows and Qt keep for the window, given to the console of a VM.

Shift+F10 opens a context menu and Alt+F4 closes the window: the page never saw
them, so the VM did not either, and Shift stayed down there. While a console has
the keyboard, those keys go to the page like the others. What Windows itself
answers (Alt+Tab, Ctrl+Esc, the Windows key) stays with it: Send Key has them.
"""

from __future__ import annotations

import sys

if sys.platform != "win32":
    raise ImportError("this module only works on Windows")

import ctypes
import importlib
import threading
from collections.abc import Callable
from ctypes import wintypes
from typing import Any

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_Procedure = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
_user32.SetWindowsHookExW.argtypes = [ctypes.c_int, _Procedure, wintypes.HINSTANCE, wintypes.DWORD]
_user32.SetWindowsHookExW.restype = wintypes.HHOOK
_user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
_user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
_user32.CallNextHookEx.restype = ctypes.c_ssize_t

_KEYBOARD = 2  # WH_KEYBOARD: the keys of one thread only, never those of other programs
F4, F10, SPACE = 0x73, 0x79, 0x20
_WITH_ALT = {F4, SPACE}
# Caps Lock, Num Lock and Scroll Lock, and the bit Qt gives each in a key event.
# Without them the page takes Num Lock for off, and switches it in the VM.
_LOCKS = {0x14: 0x100, 0x90: 0x200, 0x91: 0x400}

# Virtual key, scan code, pressed, repeated.
Deliver = Callable[[int, int, bool, bool], None]


class KeyTaker:
    """To be made in the thread of the window: Windows forgets it when that thread ends."""

    def __init__(self, deliver: Deliver) -> None:
        self.on = False
        self._deliver = deliver
        self._down: set[int] = set()
        self._procedure = _Procedure(self._key)  # kept: Windows only holds its address
        thread = threading.get_native_id()
        self._hook = _user32.SetWindowsHookExW(_KEYBOARD, self._procedure, None, thread)

    def close(self) -> None:
        _user32.UnhookWindowsHookEx(self._hook)

    def _key(self, code: int, key: int, state: int) -> int:
        if code == 0 and self._takes(key, state):
            pressed = not state >> 31 & 1
            self._deliver(key, state >> 16 & 0x1FF, pressed, pressed and bool(state >> 30 & 1))
            return 1
        return int(_user32.CallNextHookEx(None, code, key, state))

    def _takes(self, key: int, state: int) -> bool:
        if state >> 31 & 1:  # let go: goes where the press went
            taken = key in self._down
            self._down.discard(key)
            return taken
        if self.on and (key == F10 or (key in _WITH_ALT and state >> 29 & 1)):
            self._down.add(key)
            return True
        return False


def make_taker() -> KeyTaker:
    core: Any = importlib.import_module("qtpy.QtCore")
    gui: Any = importlib.import_module("qtpy.QtGui")
    app: Any = importlib.import_module("qtpy.QtWidgets").QApplication
    names = {
        F4: core.Qt.Key.Key_F4,
        F10: core.Qt.Key.Key_F10,
        SPACE: core.Qt.Key.Key_Space,
    }

    def deliver(key: int, scan: int, pressed: bool, repeated: bool) -> None:
        page = app.focusWidget()
        if page is None:
            return
        kind = core.QEvent.Type.KeyPress if pressed else core.QEvent.Type.KeyRelease
        held = app.queryKeyboardModifiers()
        locks = sum(bit for lock, bit in _LOCKS.items() if _user32.GetKeyState(lock) & 1)
        event = gui.QKeyEvent(kind, names[key], held, scan, key, locks, "", repeated)
        app.postEvent(page, event)

    return KeyTaker(deliver)
