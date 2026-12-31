"""Notification area icon for web mode, so one can tell KVM Studio is running.

Qt shows it as a StatusNotifierItem on KDE (and on GNOME with the AppIndicator
extension). Where the desktop shows no such icons, or Qt is missing, run_tray()
returns None and the caller keeps running without it.
"""

from __future__ import annotations

import contextlib
import importlib
import os
import signal
import threading
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from .. import APP_NAME
from ..i18n import Language, resolve, t
from . import qt_guard
from .session_client import SessionClient

Outcome = Literal["quit", "desktop", "backend_exited"]

# Clean shutdown: how long the guests get before offering to force.
SHUTDOWN_WAIT_S = 60
# Why a VM may not be suspended, where the text of the hypervisor says little.
_REASONS = ("vm.no_save_3d", "vm.no_save_device", "vm.copy_paste_unsaved")


def confirm_close(
    widgets: Any, core: Any, client: SessionClient, reason: str, lang: Language
) -> bool:
    """Before quitting or switching to window mode: what about the running VMs?

    VMs are run by libvirt and QEMU and keep running, unless Preferences >
    Workspace says otherwise. Returns False when the user cancels.
    """
    try:
        names = client.running()
        workspace = client.workspace()
        suspends = client.can_suspend()
    except (OSError, ValueError, KeyError):
        return True  # no backend to ask: nothing to protect
    if not names:
        return True
    box = widgets.QMessageBox
    title = t("close.title_quit" if reason == "quit" else "close.title_switch", lang)
    listing = "\n".join(f"  {n}" for n in names)
    text = t("close.still_running", lang, count=len(names)) + "\n\n" + listing
    why = t("close.why", lang)
    policy = workspace.get("on_close", "keep")
    # Read while the dialog exists: Qt deletes the check box along with it.
    checked: list[bool] = []

    def ask(buttons: list[tuple[str, Any]], info: str, checkbox: Any = None) -> int:
        dialog = box(box.Icon.Information, title, text)
        dialog.setInformativeText(info)
        made = [dialog.addButton(label, role) for label, role in buttons]
        if checkbox is not None:
            dialog.setCheckBox(checkbox)
        dialog.setDefaultButton(made[0])
        dialog.exec()
        if checkbox is not None:
            checked.append(checkbox.isChecked())
        clicked = dialog.clickedButton()
        return made.index(clicked) if clicked in made else len(made) - 1

    go = t("close.quit" if reason == "quit" else "close.restart", lang)
    cancel = (t("close.cancel", lang), box.ButtonRole.RejectRole)
    if policy == "keep":
        if not workspace.get("close_reminder", True):
            return True
        check = widgets.QCheckBox(t("close.dont_show", lang))
        if ask([(go, box.ButtonRole.AcceptRole), cancel], why, check) != 0:
            return False
        if any(checked):
            with contextlib.suppress(OSError, ValueError, KeyError):
                client.hide_reminder()
        return True
    if policy == "ask":
        offered = ["keep_running", "suspend", "shutdown"]
        if not suspends:
            offered.remove("suspend")
        roles = box.ButtonRole
        choice = ask(
            [
                (t(f"close.{o}", lang), roles.ActionRole if i else roles.AcceptRole)
                for i, o in enumerate(offered)
            ]
            + [cancel],
            why,
        )
        if choice == len(offered):
            return False
        if choice == 0:
            return True
        policy = offered[choice]
    stopped = _act(widgets, core, client, policy, title, lang)
    if stopped is None:
        left, reasons = names, {}
        with contextlib.suppress(OSError, ValueError, KeyError):
            left = client.running()
    else:
        left = [name for name, _, _ in stopped]
        reasons = {name: _reason(code, detail, lang) for name, code, detail in stopped}
    if policy == "shutdown" and not left:
        progress = _progress(widgets, title, t("close.stopping", lang), SHUTDOWN_WAIT_S, lang)
        left = names
        for second in range(SHUTDOWN_WAIT_S):
            progress.setValue(second)
            for _ in range(10):
                core.QThread.msleep(100)
                widgets.QApplication.processEvents()
            if progress.wasCanceled():
                return False
            if second % 2 == 1:
                try:
                    left = client.running()
                except (OSError, ValueError, KeyError):
                    break
                if not left:
                    break
        progress.close()
    if not left:
        return True
    lines = [f"  {n}" + (f" : {reasons[n]}" if n in reasons else "") for n in left]
    text = t("close.stuck", lang, count=len(left)) + "\n\n" + "\n".join(lines)
    # Nothing is lost by pressing Enter: powering off is never the default.
    choice = ask(
        [
            (t("close.leave_running", lang), box.ButtonRole.AcceptRole),
            (t("close.power_off", lang), box.ButtonRole.DestructiveRole),
            cancel,
        ],
        t("close.power_off_warning", lang),
    )
    if choice == 2:
        return False
    if choice == 1:
        with contextlib.suppress(OSError, ValueError, KeyError):
            client.act("poweroff")
    return True


def _progress(widgets: Any, title: str, text: str, steps: int, lang: Language) -> Any:
    progress = widgets.QProgressDialog(text, t("close.cancel", lang), 0, steps)
    progress.setWindowTitle(title)
    progress.setMinimumDuration(0)
    return progress


def _act(
    widgets: Any, core: Any, client: SessionClient, policy: str, title: str, lang: Language
) -> list[tuple[str, str, str]] | None:
    """What client.act() says, the desktop kept alive meanwhile; None without an answer."""
    answer: list[list[tuple[str, str, str]]] = []

    def work() -> None:
        with contextlib.suppress(OSError, ValueError, KeyError):
            answer.append(client.act(policy))

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(0.3)
    if thread.is_alive():
        text = "close.suspending" if policy == "suspend" else "close.stopping"
        progress = _progress(widgets, title, t(text, lang), 0, lang)
        # What is being written cannot be given up halfway.
        progress.setCancelButton(None)
        while thread.is_alive():
            core.QThread.msleep(100)
            widgets.QApplication.processEvents()
        progress.close()
    return answer[0] if answer else None


def _reason(code: str, detail: str, lang: Language) -> str:
    return t(f"close.{code}", lang) if code in _REASONS else detail


def _has_display() -> bool:
    return bool(os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"))


def run_tray(
    url: str,
    icon: Path | None,
    language: str,
    backend_alive: Callable[[], bool],
) -> Outcome | None:
    """Show the icon and block until the user quits; None if no tray is available."""
    if not _has_display():
        return None
    os.environ.setdefault("QT_API", "pyqt6")
    try:
        core: Any = importlib.import_module("qtpy.QtCore")
        gui: Any = importlib.import_module("qtpy.QtGui")
        widgets: Any = importlib.import_module("qtpy.QtWidgets")
    except ImportError:
        return None

    gui.QGuiApplication.setDesktopFileName("kvm-studio")
    app = widgets.QApplication.instance() or widgets.QApplication([])
    # The StatusNotifierItem title the desktop shows next to the icon.
    app.setApplicationName("kvm-studio")
    app.setApplicationDisplayName(APP_NAME)
    if not widgets.QSystemTrayIcon.isSystemTrayAvailable():
        return None
    app.setQuitOnLastWindowClosed(False)
    lang = resolve(language)
    qt_guard.install(widgets, lang)
    outcome: list[Outcome] = []

    def finish(result: Outcome) -> None:
        outcome.append(result)
        app.quit()

    tray = widgets.QSystemTrayIcon()
    if icon is not None and icon.is_file():
        tray.setIcon(gui.QIcon(str(icon)))
    tray.setToolTip(t("tray.tooltip", lang, url=url.split("#", 1)[0]))
    client = SessionClient(url)
    menu = widgets.QMenu()
    # Links with a single-use code: the token never reaches a command line.
    menu.addAction(t("tray.open", lang)).triggered.connect(lambda: webbrowser.open(client.link()))
    menu.addAction(t("tray.copy", lang)).triggered.connect(
        lambda: widgets.QApplication.clipboard().setText(client.link("copy"))
    )
    menu.addSeparator()

    def leave(result: Outcome) -> None:
        reason = "quit" if result == "quit" else "switch"
        if confirm_close(widgets, core, client, reason, lang):
            finish(result)

    menu.addAction(t("tray.desktop", lang)).triggered.connect(lambda: leave("desktop"))
    menu.addAction(t("tray.quit", lang)).triggered.connect(lambda: leave("quit"))
    tray.setContextMenu(menu)
    # A left click opens the page, like most tray icons.
    tray.activated.connect(
        lambda reason: (
            webbrowser.open(client.link())
            if reason == widgets.QSystemTrayIcon.ActivationReason.Trigger
            else None
        )
    )
    tray.show()

    # Watch the backend, and give Python a chance to handle Ctrl+C.
    timer = core.QTimer()
    timer.timeout.connect(lambda: None if backend_alive() else finish("backend_exited"))
    timer.start(500)
    previous = signal.signal(signal.SIGINT, lambda *_: finish("quit"))
    try:
        app.exec()
    finally:
        signal.signal(signal.SIGINT, previous)
        timer.stop()
        tray.hide()
    return outcome[0] if outcome else "quit"
