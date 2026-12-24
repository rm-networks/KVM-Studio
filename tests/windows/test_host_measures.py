"""What Windows says of its processors and of its network cards."""

from __future__ import annotations

import os
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


def test_the_processor_is_the_one_of_this_computer() -> None:
    from kvmstudio.backend.windows.win32 import Win32System

    found = Win32System().processor()
    assert found.model
    assert found.threads
    assert found.threads == os.cpu_count()
    assert found.cores
    assert found.threads % found.cores == 0


def test_the_traffic_is_the_one_of_the_cards() -> None:
    from kvmstudio.backend.windows.win32 import Win32System

    cards = Win32System().traffic()
    assert cards
    # A runner has downloaded its tools: a field read at a wrong place gives 0 or nonsense.
    assert any(0 < received < 2**50 and 0 < sent < 2**50 for received, sent in cards.values())
