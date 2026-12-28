"""What the guest agent of a VM is asked on Windows."""

from __future__ import annotations

import json
import socket
import threading
from pathlib import Path
from typing import Any

import pytest

from kvmstudio.backend.windows import agent, local_socket


def test_a_command_that_names_a_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    here, guest = socket.socketpair()
    heard: list[dict[str, Any]] = []

    def answer() -> None:
        with guest, guest.makefile("rwb", buffering=0) as line:
            for reply in (None, {"pid": 7}):
                asked = json.loads(line.readline())
                heard.append(asked)
                said = asked["arguments"]["id"] if reply is None else reply
                line.write(json.dumps({"return": said}).encode() + b"\n")

    monkeypatch.setattr(local_socket, "connect", lambda _path, timeout: here)
    thread = threading.Thread(target=answer, daemon=True)
    thread.start()
    arguments: dict[str, Any] = {
        "path": "powershell.exe",
        "arg": ["-NoProfile"],
        "capture-output": True,
    }
    assert agent.ask(tmp_path / "agent", "guest-exec", timeout=5, **arguments) == {"pid": 7}
    thread.join(5)
    assert heard[1] == {"execute": "guest-exec", "arguments": arguments}
