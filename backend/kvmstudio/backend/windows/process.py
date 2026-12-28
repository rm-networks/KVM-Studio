"""QEMU processes that outlive KVM Studio.

A process is started detached, and found again through its control socket:
closing the application, or a crash of it, stops no VM.
"""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from ..common.causes import failure
from .qmp import Event, Qmp, QmpClosed

START_TIMEOUT = 60.0


def _detached() -> dict[str, int | bool]:
    if sys.platform == "win32":
        # No console window, and Ctrl+C in ours does not reach it.
        return {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def launch(
    args: list[str],
    control: Path,
    log: Path,
    on_event: Event | None = None,
    on_close: Callable[[], None] | None = None,
    settings: dict[str, str] | None = None,
) -> Qmp:
    """Start QEMU and return its control channel; an error with what it wrote.

    settings: what is added to its environment.
    """
    log.parent.mkdir(parents=True, exist_ok=True)
    # A socket file left by a process that crashed keeps the next one from listening.
    with contextlib.suppress(FileNotFoundError):
        control.unlink()
    with log.open("wb") as errors:
        proc = subprocess.Popen(  # type: ignore[call-overload]  # noqa: S603
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=errors,
            close_fds=True,
            # QEMU looks for its own files in the current folder first: never one
            # that others write to, nor System32, whose "en-US" it takes for a keymap.
            cwd=control.parent,
            env={**os.environ, **(settings or {})},
            **_detached(),
        )
    deadline = time.monotonic() + START_TIMEOUT
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise failure(_reason(log) or f"QEMU ended with {proc.returncode}")
        try:
            qmp = Qmp(control, on_event, on_close)
        except QmpClosed:
            time.sleep(0.05)
        else:
            qmp.pid = proc.pid
            if sys.platform == "win32":
                # It outlives us: Python must not go on watching it.
                proc.returncode = 0
            return qmp
    proc.kill()
    proc.wait()
    raise failure(_reason(log) or "QEMU does not answer")


def accompany(args: list[str], folder: Path, log: Path) -> subprocess.Popen[bytes]:
    """Start a program of ours that ends with the QEMU process it serves."""
    with log.open("wb") as errors:
        proc = subprocess.Popen(  # type: ignore[call-overload]  # noqa: S603
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=errors,
            close_fds=True,
            cwd=folder,
            **_detached(),
        )
    if sys.platform == "win32":
        proc.returncode = 0  # it outlives us, as in launch()
    return proc  # type: ignore[no-any-return]


def wait_gone(pid: int, seconds: float) -> None:
    """Windows keeps the files of a process from being deleted until it is gone."""
    if sys.platform == "win32" and pid:
        from ...winapi import wait_process

        wait_process(pid, seconds)


def _reason(log: Path) -> str:
    try:
        lines = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()
    except OSError:
        return ""
    # "qemu-system-x86_64.exe: -device ...: what went wrong"
    return "\n".join(lines[-5:])


def attach(
    control: Path, on_event: Event | None = None, on_close: Callable[[], None] | None = None
) -> Qmp | None:
    """The control channel of a process already running, None when it is gone.

    QmpBusy when it runs under the control of another KVM Studio.
    """
    try:
        return Qmp(control, on_event, on_close)
    except QmpClosed:
        with contextlib.suppress(OSError):
            control.unlink()
        return None
