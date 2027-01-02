"""A guest held still while a copy of its disks begins."""

from __future__ import annotations

import threading
import time

import pytest

from kvmstudio.backend.common import freeze


class NoAgent(Exception):
    pass


def _until(done: list[str], count: int) -> list[str]:
    end = time.monotonic() + 5
    while len(done) < count and time.monotonic() < end:
        time.sleep(0.01)
    return done


def test_the_copy_begins_between_the_freeze_and_the_thaw() -> None:
    done: list[str] = []
    with freeze.held_still(lambda: done.append("freeze"), lambda: done.append("thaw"), NoAgent):
        done.append("begin")
    assert _until(done, 3) == ["freeze", "begin", "thaw"]


def test_a_guest_slow_to_answer_holds_nothing_and_is_let_go(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(freeze, "_WAIT_S", 0.05)
    done: list[str] = []
    answers = threading.Event()

    def late() -> None:
        answers.wait(5)
        done.append("freeze")

    with freeze.held_still(late, lambda: done.append("thaw"), NoAgent):
        done.append("begin")
    assert done == ["begin"]  # the copy goes on meanwhile
    answers.set()
    assert _until(done, 3) == ["begin", "freeze", "thaw"]


def test_a_slow_thaw_does_not_hold_the_copy() -> None:
    answers = threading.Event()
    begun = time.monotonic()
    with freeze.held_still(lambda: None, lambda: answers.wait(5), NoAgent):
        pass
    assert time.monotonic() - begun < 2
    answers.set()


def test_without_an_agent_nothing_is_let_go() -> None:
    done: list[str] = []

    def none() -> None:
        raise NoAgent

    with freeze.held_still(none, lambda: done.append("thaw"), NoAgent):
        done.append("begin")
    time.sleep(0.05)
    assert done == ["begin"]


def test_a_copy_that_does_not_begin_lets_the_guest_go() -> None:
    done: list[str] = []
    with (
        pytest.raises(OSError, match="full"),
        freeze.held_still(lambda: None, lambda: done.append("thaw"), NoAgent),
    ):
        raise OSError("full")
    assert _until(done, 1) == ["thaw"]
