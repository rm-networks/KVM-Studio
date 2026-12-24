"""The title bar of the window, on this Windows."""

from __future__ import annotations

import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


def test_a_title_bar_turns_dark_and_back() -> None:
    import ctypes
    from typing import Any

    from kvmstudio import winapi

    system: Any = ctypes
    user32 = system.windll.user32
    user32.CreateWindowExW.restype = ctypes.c_void_p
    visible, overlapped = 0x10000000, 0x00CF0000
    window = user32.CreateWindowExW(
        0, "STATIC", "KVM Studio", visible | overlapped, 0, 0, 300, 200, None, None, None, None
    )
    assert window
    try:
        assert winapi.set_title_bars(True) >= 1
        assert winapi.set_title_bars(False) >= 1
    finally:
        user32.DestroyWindow(ctypes.c_void_p(window))


def test_the_graphics_cards_have_names() -> None:
    from kvmstudio import winapi

    assert all(isinstance(name, str) and name for name in winapi.graphics_cards())
    assert winapi.dark_theme() in (True, False)
