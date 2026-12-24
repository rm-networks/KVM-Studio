"""LAN sharing next to the window, in a real backend process."""

from __future__ import annotations

import json
import socket
import ssl
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from kvmstudio.auth import accounts
from kvmstudio.shell.backend_process import BackendProcess


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


@pytest.fixture
def config_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, int]:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    # No helper: the firewall of this computer is left alone.
    monkeypatch.setenv("DBUS_SYSTEM_BUS_ADDRESS", "unix:path=/nonexistent")
    port = _free_port()
    path = tmp_path / "config.toml"
    path.write_text(
        f'[libvirt]\nuri = "test:///default"\n[web]\nshare_on_lan = true\nhttps_port = {port}\n',
        encoding="utf-8",
    )
    return path, port


def _get(url: str, context: ssl.SSLContext | None = None) -> Any:
    headers = {} if context else {"Authorization": "Bearer t"}
    request = urllib.request.Request(url, headers=headers)  # noqa: S310
    with urllib.request.urlopen(request, context=context, timeout=10) as answer:  # noqa: S310
        return json.load(answer)


def test_the_window_shares_too(config_path: tuple[Path, int]) -> None:
    path, port = config_path
    accounts.put("guest", "guest", "correct horse")
    backend = BackendProcess(path, "desktop", "t")
    http = backend.start()
    try:
        state = _get(f"http://127.0.0.1:{http}/api/sharing")
        assert (state["active"], state["problem"]) == (True, None)
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        # A browser has to log in as the guest.
        me = _get(f"https://127.0.0.1:{port}/api/auth/me", context)
        assert me["role"] is None
        assert me["sharing"] is True
    finally:
        backend.stop()


def test_the_window_opens_when_sharing_cannot_start(config_path: tuple[Path, int]) -> None:
    path, _port = config_path  # no guest password
    backend = BackendProcess(path, "desktop", "t")
    http = backend.start()
    try:
        state = _get(f"http://127.0.0.1:{http}/api/sharing")
        assert state["active"] is False
        assert state["problem"]
    finally:
        backend.stop()
