from __future__ import annotations

import http.client
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from kvmstudio import i18n
from kvmstudio.app import create_app
from kvmstudio.backend.linux.connection import LibvirtConnection
from kvmstudio.config import Config, load_config
from kvmstudio.shell import backend_process, tray
from kvmstudio.shell.backend_process import BackendError, BackendProcess
from kvmstudio.shell.restart import RESTART_EXIT, restart_argv
from kvmstudio.shell.web import switch_to_desktop

from .conftest import TOKEN
from .helpers import AUTH


def test_restart_argv_drops_the_mode() -> None:
    assert restart_argv(["--mode", "desktop", "--config", "/x.toml"]) == ["--config", "/x.toml"]
    assert restart_argv(["--mode=web", "--no-browser"]) == ["--no-browser"]
    assert restart_argv([]) == []


def test_restart_without_a_shell_is_refused(
    config: Config, conn: LibvirtConnection, frontend_dir: Path
) -> None:
    app = create_app(config, conn, TOKEN, mode="web", frontend_dir=frontend_dir)
    response = TestClient(app, base_url="http://127.0.0.1").post("/api/restart", headers=AUTH)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "restart.unavailable"


def test_restart_calls_the_shell(
    config: Config, conn: LibvirtConnection, frontend_dir: Path
) -> None:
    calls: list[bool] = []
    app = create_app(
        config,
        conn,
        TOKEN,
        mode="web",
        frontend_dir=frontend_dir,
        on_restart=lambda: calls.append(True),
    )
    response = TestClient(app, base_url="http://127.0.0.1").post("/api/restart", headers=AUTH)
    assert response.status_code == 202
    assert calls == [True]


def test_backend_child_exits_with_the_restart_status(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text('[libvirt]\nuri = "test:///default"\n')
    backend = BackendProcess(config, "web", "tok")
    port = backend.start()
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    client.request("POST", "/api/restart", headers={"Authorization": "Bearer tok"})
    assert client.getresponse().status == 202
    deadline = time.monotonic() + 10
    while backend.alive() and time.monotonic() < deadline:
        time.sleep(0.1)
    assert backend.returncode == RESTART_EXIT
    assert backend.wants_restart()
    backend.stop()


def test_a_backend_that_fails_relays_its_messages(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = tmp_path / "config.toml"
    config.write_text('[libvirt]\nuri = "test:///default"\n[web]\nport = "x"\n')
    with pytest.raises(BackendError):
        BackendProcess(config, "web", "tok").start()
    assert "port" in capsys.readouterr().err


def test_switch_to_desktop_saves_the_mode(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text('[interface]\nmode = "web"\n[ui]\nlanguage = "en"\n')
    switch_to_desktop(config)
    # Desktop is the default: the key leaves the file.
    assert 'mode = "web"' not in config.read_text()
    loaded = load_config(config)
    assert loaded.interface.mode == "desktop"
    assert loaded.ui.language == "en"


def test_tray_falls_back_without_a_display(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert tray.run_tray("http://127.0.0.1:60080/#token=x", None, "fr", lambda: True) is None


def test_tray_falls_back_without_a_notification_area(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("PyQt6.QtWidgets")
    monkeypatch.setenv("DISPLAY", os.environ.get("DISPLAY", ":0"))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")  # no system tray there
    assert tray.run_tray("http://127.0.0.1:60080/#token=x", None, "fr", lambda: True) is None


def test_tray_labels() -> None:
    assert i18n.t("tray.desktop", i18n.resolve("fr")) == "Passer en mode fenêtre"
    assert i18n.t("tray.desktop", i18n.resolve("en")) == "Switch to Window Mode"


def test_children_never_import_from_the_current_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from kvmstudio.shell import restart
    from kvmstudio.shell.backend_process import BackendProcess

    backend = BackendProcess(tmp_path / "config.toml", "web", "tok", 60080)
    assert backend._args[1:3] == ["-P", "-m"]
    seen: list[list[str]] = []
    monkeypatch.setattr(os, "execv", lambda _exe, args: seen.append(args))
    restart.exec_restart()
    assert seen[0][1:3] == ["-P", "-m"]


def test_the_mode_of_the_command_line_stays_unless_another_is_chosen(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from kvmstudio.config import load_config
    from kvmstudio.shell import restart

    seen: list[list[str]] = []
    monkeypatch.setattr(os, "execv", lambda _exe, args: seen.append(args[4:]))
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "argv", ["kvm-studio", "--mode", "web", "--no-browser"])
    path = tmp_path / "config.toml"
    path.write_text('[interface]\nmode = "desktop"\n', encoding="utf-8")
    config = load_config(path)
    assert not restart.mode_chosen(config, path)
    restart.exec_restart(keep_mode=True)
    path.write_text('[interface]\nmode = "web"\n', encoding="utf-8")
    assert restart.mode_chosen(config, path)
    restart.exec_restart()
    assert seen == [["--mode", "web", "--no-browser"], ["--no-browser"]]


def test_sigterm_stops_the_backend_cleanly(tmp_path: Path) -> None:
    """A logout sends SIGTERM: the backend still runs its cleanup (sharing port)."""
    import signal

    config = tmp_path / "config.toml"
    config.write_text('[libvirt]\nuri = "test:///default"\n')
    backend = BackendProcess(config, "desktop", "tok")
    backend.start()
    proc = backend._proc
    assert proc is not None
    proc.send_signal(signal.SIGTERM)
    assert proc.wait(timeout=10) == 0  # the default handler would give -SIGTERM
    backend.stop()


@pytest.mark.skipif(sys.platform == "win32", reason="signals of Unix")
def test_a_signal_is_never_lost_whenever_it_comes() -> None:
    """Around the start of the wait, at every moment: one that slipped by left it for ever."""
    code = (
        "import signal; from kvmstudio.shell.backend_process import Stop\n"
        "Stop.PAUSE_S = 0.01\n"
        "for i in range(400):\n"
        "    stop = Stop(); signal.signal(signal.SIGALRM, stop._on_signal)\n"
        "    signal.setitimer(signal.ITIMER_REAL, 1e-6 + i * 1e-7); stop.wait()\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True, timeout=30)  # noqa: S603


def test_a_window_does_not_outlive_the_program(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    program = tmp_path / "program.py"
    program.touch()
    clock = [100.0]
    monkeypatch.setattr(backend_process, "PROGRAM", program)
    monkeypatch.setattr("kvmstudio.shell.backend_process.time.monotonic", lambda: clock[0])
    process = backend_process.BackendProcess(tmp_path / "config.toml", "desktop", "t")
    monkeypatch.setattr(process, "_proc", SimpleNamespace(poll=lambda: None))
    assert process.alive()
    program.unlink()
    assert process.alive()  # an upgrade, perhaps
    program.touch()
    clock[0] += 60
    assert process.alive()
    program.unlink()
    assert process.alive()
    clock[0] += backend_process.GONE_AFTER_S + 1
    assert not process.alive()
    process.outlives_package = True
    assert process.alive()
