"""Startup errors in a window when there is no terminal to read them.

Started from the application menu, the program has nowhere visible to print:
a missing or incompatible library would make it fail in silence. Only the
standard library is imported here, so that this still works when the rest of
the package does not import.
"""

from __future__ import annotations

import contextlib
import os
import sys
import traceback
from typing import TextIO

APP = "KVM Studio"
KEPT = 20_000


class _Recorder:
    """stderr as it was, plus a copy of the last messages written to it."""

    def __init__(self, stream: TextIO) -> None:
        self._stream = stream
        self.text = ""

    def write(self, text: str) -> int:
        self.text = (self.text + text)[-KEPT:]
        return self._stream.write(text)

    def flush(self) -> None:
        self._stream.flush()

    def isatty(self) -> bool:
        return False

    def __getattr__(self, name: str) -> object:
        return getattr(self._stream, name)


def name_process(name: str = "kvm-studio") -> None:
    """What the system monitor of Linux shows, where it would say "python3"."""
    if sys.platform == "linux":
        with contextlib.suppress(OSError), open("/proc/self/comm", "w", encoding="ascii") as comm:
            comm.write(name)


def _has_terminal() -> bool:
    try:
        return sys.stderr.isatty()
    except (AttributeError, ValueError):
        return False


def _has_display() -> bool:
    if sys.platform == "win32":
        return True
    return bool(os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"))


def run() -> int:
    name_process()
    hidden = sys.stderr is None  # started from a shortcut of Windows: no console at all
    if hidden:
        # Windows calls this file a terminal, which nobody reads.
        sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
        # Where the windows that choose a file start, instead of the program's folder.
        os.chdir(os.path.expanduser("~"))
    if not hidden and (_has_terminal() or not _has_display()):
        from .cli import main

        return main()
    recorder = _Recorder(sys.stderr)
    sys.stderr = recorder
    code: int | str | None
    try:
        from .cli import main

        code = main()
    except SystemExit as exc:
        code = exc.code
    except Exception:
        traceback.print_exc()
        code = 1
    finally:
        sys.stderr = recorder._stream
    if code not in (0, None) and recorder.text.strip():
        show_error(recorder.text.strip())
    return code if isinstance(code, int) else 1


def _texts() -> tuple[str, str]:
    try:
        from .i18n import t

        return t("startup.failed_title"), t("startup.failed")
    except Exception:
        return f"{APP} did not start", f"{APP} did not start. The messages below say why."


def show_error(details: str) -> None:
    """A message box with the messages unfolded on demand, when Qt is there."""
    title, text = _texts()
    if not _qt_box(title, text, details) and sys.platform == "win32":
        import ctypes

        message = f"{text}\n\n{details[-1500:]}"
        ctypes.windll.user32.MessageBoxW(None, message, title, 0x10)  # an error icon


def _qt_box(title: str, text: str, details: str) -> bool:
    try:
        from qtpy.QtWidgets import QApplication, QMessageBox
    except Exception:
        return False
    app = QApplication.instance() or QApplication([APP])
    box = QMessageBox(QMessageBox.Icon.Critical, title, text)
    box.setDetailedText(details)
    # The last line of a traceback or message is usually the one that tells.
    box.setInformativeText(details.splitlines()[-1][:300])
    box.exec()
    del app
    return True
