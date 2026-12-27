from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from kvmstudio.shell.clipboard import DesktopApi


class FakeClipboard:
    def __init__(self) -> None:
        self.text = ""
        self.view: object = None

    def read(self) -> str:
        return self.text

    def write(self, text: str) -> None:
        self.text = text

    def files(self) -> list[str]:
        return ["/copied.iso"]

    def watch_drops(self, view: object) -> None:
        self.view = view

    def dropped(self) -> list[str]:
        return ["/dropped.iso"]


def test_desktop_api_reads_and_writes_the_clipboard() -> None:
    board = FakeClipboard()
    api = DesktopApi(board)
    api.write_clipboard("Façade : 5 €")
    assert board.text == "Façade : 5 €"
    assert api.read_clipboard() == "Façade : 5 €"


def test_desktop_api_ignores_non_text() -> None:
    board = FakeClipboard()
    DesktopApi(board).write_clipboard(42)  # type: ignore[arg-type]
    assert board.text == ""


def test_only_intended_methods_are_public() -> None:
    # pywebview exposes every public method to the page.
    public = [name for name in dir(DesktopApi) if not name.startswith("_")]
    assert public == [
        "choose_file",
        "choose_folder",
        "clipboard_files",
        "close_answered",
        "close_window",
        "dropped_files",
        "guard_close",
        "open_link",
        "read_clipboard",
        "save_file",
        "set_dark",
        "set_fullscreen",
        "take_keys",
        "toggle_fullscreen",
        "write_clipboard",
    ]


def test_the_files_dropped_and_copied() -> None:
    board = FakeClipboard()
    api = DesktopApi(board)
    api._watch_drops()
    assert board.view is None
    api._attach(SimpleNamespace(native=SimpleNamespace(webview="view")))
    api._watch_drops()
    assert board.view == "view"
    assert (api.dropped_files(), api.clipboard_files()) == (["/dropped.iso"], ["/copied.iso"])


def test_folder_picker_without_window() -> None:
    assert DesktopApi(FakeClipboard()).choose_folder() is None


def test_save_file_writes_where_the_dialog_says(tmp_path: Path) -> None:
    target = tmp_path / "chosen.json"

    asked: list[str] = []

    class Window:
        def create_file_dialog(self, kind: object, save_filename: str) -> tuple[str]:
            asked.append(save_filename)
            return (str(target),)

    api = DesktopApi(FakeClipboard())
    api._attach(Window())
    assert api.save_file("networks.json", '{"a": "é"}') is True
    assert target.read_text(encoding="utf-8") == '{"a": "é"}'
    assert asked == ["networks.json"]
    # A name with a folder in it, or no window: nothing asked, nothing written.
    assert api.save_file("../x.json", "{}") is False
    assert DesktopApi(FakeClipboard()).save_file("x.json", "{}") is False
    assert asked == ["networks.json"]


def test_choose_file_offers_what_is_asked(tmp_path: Path) -> None:
    asked: list[tuple[str, tuple[str, ...]]] = []

    class Window:
        def create_file_dialog(
            self, kind: object, directory: str, file_types: tuple[str, ...]
        ) -> tuple[str]:
            asked.append((directory, file_types))
            return (str(tmp_path / "appliance.qcow2"),)

    api = DesktopApi(FakeClipboard())
    api._attach(Window())
    assert api.choose_file("disk", str(tmp_path)) == str(tmp_path / "appliance.qcow2")
    assert asked[0][0] == str(tmp_path)
    assert "*.qcow2" in asked[0][1][0]
    assert DesktopApi(FakeClipboard()).choose_file("disk") is None
    assert api.choose_file("other") is None


def test_desktop_api_opens_only_https_links(monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    api = DesktopApi(FakeClipboard())
    for url in ("https://example.org/a.iso", "file:///etc/passwd", "javascript:alert(1)", 3):
        api.open_link(url)  # type: ignore[arg-type]
    assert opened == ["https://example.org/a.iso"]


def test_set_fullscreen_remembers_the_state() -> None:
    class Window:
        toggles = 0
        maximized = 0
        native = SimpleNamespace(isMaximized=lambda: False)

        def toggle_fullscreen(self) -> None:
            self.toggles += 1

        def maximize(self) -> None:
            self.maximized += 1

    api = DesktopApi(FakeClipboard())
    window = Window()
    api._attach(window)
    assert api.set_fullscreen(True) is False
    assert api.set_fullscreen(True) is True
    assert window.toggles == 1
    api.toggle_fullscreen()
    assert api.set_fullscreen(False) is False
    assert window.toggles == 2
    assert window.maximized == 0
    # It takes its whole screen again when it did before.
    window.native = SimpleNamespace(isMaximized=lambda: True)
    api.toggle_fullscreen()
    api.toggle_fullscreen()
    assert window.maximized == 1


def test_closing_waits_for_the_page_once() -> None:
    scripts: list[str] = []

    class Window:
        destroyed = False

        def evaluate_js(self, script: str) -> None:
            scripts.append(script)

        def destroy(self) -> None:
            self.destroyed = True

    api = DesktopApi(FakeClipboard())
    window = Window()
    api._attach(window)
    assert api._on_closing() is True  # page not ready: nothing to ask
    api.guard_close(True)
    assert api._on_closing() is False
    api.close_answered()
    assert api._on_closing() is False
    # No answer this time: the next request closes.
    assert api._on_closing() is True
    api.close_window()
    assert window.destroyed
    assert api._on_closing() is True


def test_window_does_not_reconnect_to_a_restarted_compositor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from kvmstudio.shell import desktop

    monkeypatch.setenv("QT_WAYLAND_RECONNECT", "1")
    desktop._qt_environment("auto")
    assert os.environ["QT_WAYLAND_RECONNECT"] == "0"


def test_what_draws_the_window_on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    from kvmstudio.shell import desktop

    cards = ["Intel(R) UHD Graphics"]
    monkeypatch.setattr(desktop, "_cards", lambda: cards)
    assert desktop._drawing("auto", {}) == {}
    cards.append("NVIDIA GeForce RTX 3060")
    assert desktop._drawing("auto", {}) == {"QSG_RHI_BACKEND": "opengl"}
    assert desktop._drawing("software", {}) == {"QT_QUICK_BACKEND": "software"}
    assert desktop._drawing("software", {"QSG_RHI_BACKEND": "d3d11"}) == {}


def test_the_console_may_keep_the_mouse() -> None:
    from enum import Enum
    from types import SimpleNamespace

    from kvmstudio.shell.desktop import _allow_mouse_lock

    Feature = Enum("Feature", ["MouseLock", "Geolocation"])
    answers: list[tuple[object, object]] = []

    class Page:
        PermissionPolicy = SimpleNamespace(PermissionGrantedByUser="granted")

        def setFeaturePermission(self, _url: object, feature: object, policy: object) -> None:
            answers.append((feature, policy))

        def onFeaturePermissionRequested(self, url: object, feature: object) -> None:
            self.setFeaturePermission(url, feature, "denied")

    _allow_mouse_lock(Page)
    Page().onFeaturePermissionRequested("url", Feature.MouseLock)
    Page().onFeaturePermissionRequested("url", Feature.Geolocation)
    assert answers == [(Feature.MouseLock, "granted"), (Feature.Geolocation, "denied")]
