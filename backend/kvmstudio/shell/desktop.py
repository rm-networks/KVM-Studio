"""Desktop mode: the frontend runs in a native pywebview window."""

from __future__ import annotations

import contextlib
import importlib.util
import os
import sys
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .. import APP_NAME
from ..auth.token import new_token
from ..config import Config, default_config_path
from ..frontend import find_frontend_dir
from ..i18n import resolve, t
from . import qt_guard
from .backend_process import BackendError, BackendProcess
from .clipboard import DesktopApi, make_clipboard
from .restart import exec_restart, mode_chosen

# Smoke test: close the window that many seconds after the page loaded.
SMOKE_ENV = "KVMSTUDIO_SMOKE_SECONDS"

# Must match packaging/desktop/kvm-studio.desktop: on Wayland the compositor
# takes the window icon from the desktop entry with this id.
# In a Flatpak, that entry has the name of the application.
DESKTOP_ID = os.environ.get("FLATPAK_ID", "kvm-studio")


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except ModuleNotFoundError:
        return False


def _has_qt() -> bool:
    os.environ.setdefault("QT_API", "pyqt6")
    return _has_module("qtpy") and _has_module("PyQt6.QtWebEngineWidgets")


def _set_app_id() -> None:
    if sys.platform == "win32":
        from ..winapi import set_application_id

        set_application_id(DESKTOP_ID)
        return
    from qtpy.QtGui import QGuiApplication

    QGuiApplication.setDesktopFileName(DESKTOP_ID)


def _qt_environment(rendering: str) -> None:
    """Environment of the window process, set before Qt starts."""
    # Plasma asks Qt to reconnect when the compositor restarts after a crash.
    # Qt WebEngine does not come back from it: the window stays frozen and has
    # to be killed. Without reconnection the window closes; the VMs keep
    # running in libvirt and KVM Studio finds them again when reopened.
    os.environ["QT_WAYLAND_RECONNECT"] = "0"
    if sys.platform == "win32":
        os.environ.update(_drawing(rendering, os.environ))


def _drawing(rendering: str, env: Mapping[str, str]) -> dict[str, str]:
    """What Qt draws the window with on Windows; what the person set themselves stays.

    With Direct3D and an NVIDIA card, Qt WebEngine shows pictures that are not
    finished: black squares wherever something moves (QTBUG-123181).
    """
    if "QSG_RHI_BACKEND" in env or "QT_QUICK_BACKEND" in env:
        return {}
    if rendering == "software":
        return {"QT_QUICK_BACKEND": "software"}
    if rendering == "opengl" or any("nvidia" in card.lower() for card in _cards()):
        return {"QSG_RHI_BACKEND": "opengl"}
    return {}


def _cards() -> list[str]:
    if sys.platform != "win32":
        return []
    from ..winapi import graphics_cards

    return graphics_cards()


def _starts_dark(theme: str) -> bool:
    """Before the page is there to say it."""
    if sys.platform != "win32" or theme != "system":
        return theme == "dark"
    from ..winapi import dark_theme

    return dark_theme()


def _small_screen(width: int, height: int) -> bool:
    """Windows centres a window even when its title bar then leaves the screen."""
    if sys.platform != "win32":
        return False
    from ..winapi import work_area

    room = work_area()
    return room[0] < width or room[1] < height


def run(config: Config, config_path: Path | None = None, page: str | None = None) -> int:
    try:
        import webview
    except ImportError:
        print(t("cli.no_pywebview"), file=sys.stderr)
        return 1

    _qt_environment(config.ui.rendering)
    if not _has_qt():
        print(t("cli.no_web_engine"), file=sys.stderr)
        return 1

    _set_app_id()
    api = DesktopApi(make_clipboard())
    if sys.platform == "win32":
        from .keys_windows import make_taker

        api._keys = make_taker()
    frontend_dir = find_frontend_dir()
    icon = frontend_dir / "logo.png" if frontend_dir else None

    token = new_token()
    backend = BackendProcess(config_path or default_config_path(), "desktop", token)
    backend.outlives_package = page == "uninstall"
    try:
        port = backend.start()
    except BackendError as exc:
        print(exc, file=sys.stderr)
        return 1
    restart = threading.Event()
    try:
        query = f"?page={page}" if page else ""
        width, height = (760, 600) if page else (1280, 800)
        window = webview.create_window(
            APP_NAME,
            f"http://127.0.0.1:{port}/{query}#token={token}",
            width=width,
            height=height,
            min_size=(700, 520) if page else (900, 600),
            maximized=not page and _small_screen(width, height),
            js_api=api,
        )
        if window is None:
            print(t("cli.no_window"), file=sys.stderr)
            return 1
        api._attach(window)
        window.events.closing += api._on_closing
        window.events.shown += api._watch_drops
        window.events.shown += lambda: api.set_dark(_starts_dark(config.ui.theme))
        if seconds := os.environ.get(SMOKE_ENV):
            api._close_allowed = True
            _close_after_load(window, float(seconds))

        def watch_backend() -> None:
            # A restart request (mode change) ends the backend: close the window.
            while backend.alive():
                time.sleep(0.5)
            if backend.wants_restart():
                restart.set()
            api._close_allowed = True
            with contextlib.suppress(Exception):  # already closed by the user
                window.destroy()

        threading.Thread(target=watch_backend, daemon=True).start()
        _allow_mouse_lock(importlib.import_module("webview.platforms.qt").BrowserView.WebPage)
        qt_guard.install(importlib.import_module("qtpy.QtWidgets"), resolve(config.ui.language))
        webview.start(gui="qt", icon=str(icon) if icon and icon.is_file() else None)
    finally:
        backend.stop()
    if restart.is_set():
        exec_restart(keep_mode=not mode_chosen(config, config_path))
    _leave()
    return 0


def _allow_mouse_lock(page: Any) -> None:
    """Let a console keep the mouse: pywebview refuses it to every page.

    The window never shows another page than ours.
    """
    answer = page.onFeaturePermissionRequested

    def asked(self: Any, url: Any, feature: Any) -> None:
        if feature == type(feature).MouseLock:
            self.setFeaturePermission(url, feature, page.PermissionPolicy.PermissionGrantedByUser)
        else:
            answer(self, url, feature)

    page.onFeaturePermissionRequested = asked


def _leave() -> None:
    """End now, with the window closed and the backend stopped.

    When the page asks to close, pywebview then waits for that page to take the
    answer, in a thread that Python would wait for: the process never ended.
    """
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(OSError, ValueError):
            stream.flush()
    os._exit(0)


def _close_after_load(window: Any, seconds: float) -> None:
    def on_loaded() -> None:
        title = window.evaluate_js("document.title")
        print(f"SMOKE loaded {title}", flush=True)
        threading.Timer(seconds, window.destroy).start()

    window.events.loaded += on_loaded
