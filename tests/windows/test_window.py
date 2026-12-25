"""The window and the programs it starts, on this Windows."""

from __future__ import annotations

import subprocess
import sys
import time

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


def test_a_program_ends_with_the_one_that_started_it() -> None:
    script = (
        "import subprocess, sys; from kvmstudio.winapi import end_with_us; "
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], "
        "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
        "end_with_us(p.pid); print(p.pid, flush=True); sys.stdin.read()"
    )
    parent = subprocess.Popen(  # noqa: S603
        [sys.executable, "-c", script], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    )
    assert parent.stdout is not None
    child = parent.stdout.readline().strip()
    assert _runs(child)
    parent.kill()
    parent.wait()
    for _ in range(100):
        if not _runs(child):
            return
        time.sleep(0.05)
    raise AssertionError("it still runs")


def _runs(pid: str) -> bool:
    listed = subprocess.run(  # noqa: S603
        ["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"],  # noqa: S607
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    return f'"{pid}"' in listed.stdout


def test_a_console_gets_the_keys_the_window_keeps() -> None:
    import ctypes
    import importlib
    from ctypes import wintypes
    from typing import Any

    keys: Any = importlib.import_module("kvmstudio.shell.keys_windows")

    system: Any = ctypes
    user32 = system.windll.user32
    user32.CreateWindowExW.restype = ctypes.c_void_p
    window = ctypes.c_void_p(
        user32.CreateWindowExW(0, "STATIC", "keys", 0, 0, 0, 9, 9, None, None, None, None)
    )
    got: list[tuple[int, int, bool, bool]] = []
    taker = keys.KeyTaker(lambda *key: got.append(key))
    message = wintypes.MSG()

    def press(key: int, scan: int, *, alt: bool = False) -> int:
        """How many of its two messages the window still gets."""
        for up in (False, True):
            state = 1 | scan << 16 | alt << 29 | (0b11 << 30 if up else 0)
            user32.PostMessageW(window, 0x105 if up else 0x104, key, ctypes.c_ssize_t(state))
        left = 0
        while user32.PeekMessageW(ctypes.byref(message), window, 0x100, 0x109, 1):
            left += 1
        return left

    try:
        assert press(keys.F10, 68) == 2  # the console does not have the keyboard
        taker.on = True
        assert press(keys.F10, 68) == 0
        assert press(keys.F4, 62, alt=True) == 0
        assert press(keys.F4, 62) == 2  # without Alt it reaches the page by itself
        assert got == [
            (keys.F10, 68, True, False),
            (keys.F10, 68, False, False),
            (keys.F4, 62, True, False),
            (keys.F4, 62, False, False),
        ]
    finally:
        taker.close()
        user32.DestroyWindow(window)
