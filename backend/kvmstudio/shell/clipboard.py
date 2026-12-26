"""Host clipboard for the desktop window, exposed to the page through pywebview.

The embedded web engine does not grant the page access to the system clipboard,
so the frontend calls window.pywebview.api.read_clipboard() / write_clipboard().
pywebview runs those calls in worker threads, while toolkit clipboards must be
used from the GUI thread: each backend hops to it and waits for the result.
"""

from __future__ import annotations

import importlib
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Any, Protocol

CLIPBOARD_TIMEOUT = 5.0
MAX_SAVED_TEXT = 4 * 1024 * 1024


class HostClipboard(Protocol):
    def read(self) -> str: ...
    def write(self, text: str) -> None: ...
    def files(self) -> list[str]: ...
    def watch_drops(self, view: Any) -> None: ...
    def dropped(self) -> list[str]: ...


# Same suffixes as services.browse.DISK_SUFFIXES.
FILE_TYPES = {
    "disk": ("Disk images (*.qcow2;*.raw;*.img)", "All files (*.*)"),
    "image": ("Disc images (*.iso;*.img)", "All files (*.*)"),
    "appliance": (
        "Virtual machines and disks (*.ova;*.ovf;*.vmdk;*.vdi;*.vhd;*.vhdx;*.qcow2;*.raw;*.img)",
        "All files (*.*)",
    ),
    "file": ("All files (*.*)",),
}


class DesktopApi:
    """Object handed to pywebview as js_api: every public method is callable from JS."""

    def __init__(self, clipboard: HostClipboard) -> None:
        self._clipboard = clipboard
        self._window: Any = None
        # pywebview only toggles: remember the state to set it.
        self._fullscreen = False
        # How the window was before: pywebview leaves full screen for a plain one.
        self._maximized = False
        # The page asks what to do with running VMs before the window closes.
        self._close_guarded = False
        self._close_allowed = False
        self._close_pending = False
        # What takes the keys the window would keep (Windows).
        self._keys: Any = None

    def _attach(self, window: Any) -> None:
        self._window = window

    def toggle_fullscreen(self) -> None:
        """The page's own Fullscreen API is not honoured by the embedded engine."""
        if self._window is None:
            return
        if not self._fullscreen:
            self._maximized = bool(self._window.native.isMaximized())  # Qt everywhere
        self._window.toggle_fullscreen()
        self._fullscreen = not self._fullscreen
        if not self._fullscreen and self._maximized:
            self._window.maximize()

    def set_fullscreen(self, on: bool) -> bool:
        """Full screen on or off for the console; returns the state before."""
        before = self._fullscreen
        if isinstance(on, bool) and on != before:
            self.toggle_fullscreen()
        return before

    def set_dark(self, dark: bool) -> None:
        """The page is dark or light: the title bar goes with it (Windows)."""
        if sys.platform == "win32" and isinstance(dark, bool):
            from ..winapi import set_title_bars

            set_title_bars(dark)

    def take_keys(self, on: bool) -> None:
        """A console has the keyboard: it gets Shift+F10 and Alt+F4 too (Windows)."""
        if self._keys is not None and isinstance(on, bool):
            self._keys.on = on

    def close_window(self) -> None:
        """Close for good (the uninstall assistant, Quit, or after the reminder)."""
        self._close_allowed = True
        if self._window is not None:
            self._window.destroy()

    def guard_close(self, on: bool) -> None:
        """The page handles closing requests itself (running VMs reminder)."""
        self._close_guarded = bool(on)

    def close_answered(self) -> None:
        """The page got the closing request: a second one is not a stuck page."""
        self._close_pending = False

    def _on_closing(self) -> bool:
        """pywebview closing event: False keeps the window open for the page to ask."""
        if self._close_allowed or not self._close_guarded or self._window is None:
            return True
        if self._close_pending:
            # The page never answered the previous request: do not trap the user.
            return True
        self._close_pending = True
        window = self._window
        threading.Thread(
            target=lambda: window.evaluate_js("window.dispatchEvent(new Event('kvmstudio:close'))"),
            daemon=True,
        ).start()
        return False

    def choose_folder(self, start: str | None = None) -> str | None:
        """Native folder picker (Preferences, ISO libraries)."""
        if self._window is None:
            return None
        import webview

        kind = getattr(webview, "FileDialog", None)
        folder_kind = kind.FOLDER if kind is not None else webview.FOLDER_DIALOG
        result = self._window.create_file_dialog(folder_kind, directory=start or "")
        return str(Path(result[0])) if result else None

    def choose_file(self, kind: str, start: str | None = None) -> str | None:
        """Native file picker: a disk image, a disc image, or any file."""
        if self._window is None or kind not in FILE_TYPES:
            return None
        import webview

        dialogs = getattr(webview, "FileDialog", None)
        open_kind = dialogs.OPEN if dialogs is not None else webview.OPEN_DIALOG
        result = self._window.create_file_dialog(
            open_kind,
            directory=start or "",
            file_types=FILE_TYPES[kind],
        )
        return str(Path(result[0])) if result else None

    def save_file(self, name: str, text: str) -> bool:
        """Save dialog, then writes the text (network export).

        The engine's own downloads go through pywebview, whose Qt handler calls a
        method Qt 6 no longer has and takes the whole window down.
        """
        if self._window is None or not isinstance(name, str) or not isinstance(text, str):
            return False
        if Path(name).name != name or len(text) > MAX_SAVED_TEXT:
            return False
        import webview

        kind = getattr(webview, "FileDialog", None)
        save_kind = kind.SAVE if kind is not None else webview.SAVE_DIALOG
        result = self._window.create_file_dialog(save_kind, save_filename=name)
        if not result:
            return False
        path = result if isinstance(result, str) else result[0]
        Path(path).write_text(text, encoding="utf-8")
        return True

    def open_link(self, url: str) -> None:
        """A help link, in the default browser (the window never leaves the app)."""
        if isinstance(url, str) and url.startswith("https://"):
            webbrowser.open(url)

    def read_clipboard(self) -> str:
        return self._clipboard.read()

    def write_clipboard(self, text: str) -> None:
        if isinstance(text, str):
            self._clipboard.write(text)

    def clipboard_files(self) -> list[str]:
        """The files copied in the file manager of the computer."""
        return self._clipboard.files()

    def dropped_files(self) -> list[str]:
        """Where the files of the last drop are: the page only gets their names."""
        return self._clipboard.dropped()

    def _watch_drops(self) -> None:
        if self._window is not None:
            self._clipboard.watch_drops(self._window.native.webview)


def _local_files(mime: Any) -> list[str]:
    return [str(Path(url.toLocalFile())) for url in mime.urls() if url.isLocalFile()]


def _qt_clipboard() -> HostClipboard:
    # Imported by name: Qt is optional and its stubs differ between machines.
    core = importlib.import_module("qtpy.QtCore")
    widgets = importlib.import_module("qtpy.QtWidgets")

    base: Any = core.QObject

    class Bridge(base):  # type: ignore[misc]
        view: Any = None
        drop: tuple[str, ...] = ()

        @core.Slot(result=str)  # type: ignore[untyped-decorator]
        def read(self) -> str:
            return str(widgets.QApplication.clipboard().text())

        @core.Slot(str)  # type: ignore[untyped-decorator]
        def write(self, text: str) -> None:
            widgets.QApplication.clipboard().setText(text)

        @core.Slot(result="QStringList")  # type: ignore[untyped-decorator]
        def files(self) -> list[str]:
            return _local_files(widgets.QApplication.clipboard().mimeData())

        @core.Slot()  # type: ignore[untyped-decorator]
        def watch(self) -> None:
            self.view.installEventFilter(self)

        def eventFilter(self, _view: Any, event: Any) -> bool:
            if event.type() == core.QEvent.Type.Drop:
                self.drop = tuple(_local_files(event.mimeData()))
            return False

    # Created here, in the main thread, which is where pywebview runs the Qt loop.
    bridge = Bridge()
    blocking = core.Qt.ConnectionType.BlockingQueuedConnection

    def in_gui_thread() -> bool:
        return bool(core.QThread.currentThread() is bridge.thread())

    class QtClipboard:
        def read(self) -> str:
            if in_gui_thread():
                return str(bridge.read())
            return str(
                core.QMetaObject.invokeMethod(bridge, "read", blocking, core.Q_RETURN_ARG(str))
            )

        def write(self, text: str) -> None:
            if in_gui_thread():
                bridge.write(text)
            else:
                core.QMetaObject.invokeMethod(bridge, "write", blocking, core.Q_ARG(str, text))

        def files(self) -> list[str]:
            if in_gui_thread():
                return list(bridge.files())
            answer = core.Q_RETURN_ARG("QStringList")
            return list(core.QMetaObject.invokeMethod(bridge, "files", blocking, answer))

        def watch_drops(self, view: Any) -> None:
            bridge.view = view
            if in_gui_thread():
                bridge.watch()
            else:
                core.QMetaObject.invokeMethod(bridge, "watch", blocking)

        def dropped(self) -> list[str]:
            return list(bridge.drop)

    return QtClipboard()


def make_clipboard() -> HostClipboard:
    return _qt_clipboard()
