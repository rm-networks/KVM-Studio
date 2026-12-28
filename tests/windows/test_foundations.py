"""The pieces the Windows backend stands on: QMP, local sockets, UEFI variables."""

from __future__ import annotations

import shutil
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from kvmstudio.backend.types import SharedFolder
from kvmstudio.backend.windows import firmware, local_socket
from kvmstudio.backend.windows.folders import Server
from kvmstudio.backend.windows.qmp import Qmp, QmpClosed, QmpError
from kvmstudio.backend.windows.store import Machine

QEMU = shutil.which("qemu-system-x86_64")
needs_qemu = pytest.mark.skipif(QEMU is None, reason="QEMU is not installed")


@pytest.fixture
def machine(tmp_path: Path) -> Iterator[tuple[subprocess.Popen[bytes], Path]]:
    """A QEMU process without a machine, listening on its control socket."""
    path = tmp_path / "q"
    proc = subprocess.Popen(  # noqa: S603
        [str(QEMU), "-machine", "none", "-nodefaults", "-display", "none",
         "-qmp", f"unix:{path},server=on,wait=off"],
    )  # fmt: skip
    deadline = time.monotonic() + 20
    while not path.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    yield proc, path
    proc.kill()
    proc.wait()


@needs_qemu
def test_qmp_runs_commands_and_reports_refusals(
    machine: tuple[subprocess.Popen[bytes], Path],
) -> None:
    qmp = Qmp(machine[1])
    assert qmp.version >= (6, 0, 0)
    assert qmp.execute("query-status")["status"]
    with pytest.raises(QmpError) as refused:
        qmp.execute("netdev_del", id="absent")
    assert "absent" in str(refused.value)
    started = time.monotonic()
    qmp.close()
    # Windows does not wake a thread that reads by itself: this took 5 s for every VM.
    assert time.monotonic() - started < 2
    assert machine[0].poll() is None, "closing the channel leaves the process running"


@needs_qemu
def test_the_folders_are_served_again_when_the_guest_comes_back(tmp_path: Path) -> None:
    path = tmp_path / "f"
    proc = subprocess.Popen(  # noqa: S603
        [str(QEMU), "-machine", "none", "-nodefaults", "-display", "none",
         "-chardev", f"socket,id=folders,path={path},server=on,wait=off"],
    )  # fmt: skip
    vm = Machine("a", "a", 64, 1, "q35", folders=[SharedFolder("Work", str(tmp_path), False)])
    server = Server()
    try:
        server.start(vm, path)
        first = _connection(server, None)
        server.again("a")
        assert _connection(server, first) is not None
    finally:
        server.stop("a")
        proc.kill()
        proc.wait()


@needs_qemu
def test_qemu_sees_at_once_that_a_connection_was_left(
    machine: tuple[subprocess.Popen[bytes], Path], tmp_path: Path
) -> None:
    """While the guest reads nothing: its first words would go to the connection that is over."""
    qmp = Qmp(machine[1])
    address = {"type": "unix", "data": {"path": str(tmp_path / "f")}}
    backend = {"type": "socket", "data": {"addr": address, "server": True, "wait": False}}
    qmp.execute("chardev-add", id="folders", backend=backend)

    def left() -> bool:
        [name] = [c["filename"] for c in qmp.execute("query-chardev") if c["label"] == "folders"]
        return str(name).startswith("disconnected")

    def wait(state: bool) -> bool:
        deadline = time.monotonic() + 5
        while left() is not state and time.monotonic() < deadline:
            time.sleep(0.02)
        return left() is state

    sock = local_socket.connect(tmp_path / "f")
    assert wait(False)
    local_socket.leave(sock)
    assert wait(True)
    qmp.close()


def _connection(server: Server, former: object) -> object:
    """The connection the folders are served on, once it is not the former one."""
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        now = server._open.get("a")
        if now not in (None, former):
            return now
        time.sleep(0.02)
    return None


@needs_qemu
def test_qmp_tells_when_the_process_ends(
    machine: tuple[subprocess.Popen[bytes], Path],
) -> None:
    events: list[str] = []
    ended = threading.Event()
    qmp = Qmp(machine[1], on_event=lambda name, _data: events.append(name), on_close=ended.set)
    qmp.execute("quit")
    assert ended.wait(10)
    assert "SHUTDOWN" in events
    assert qmp.closed
    with pytest.raises(QmpClosed):
        qmp.execute("query-status")


def test_qmp_without_a_process(tmp_path: Path) -> None:
    with pytest.raises(QmpClosed):
        Qmp(tmp_path / "nobody")


def test_a_path_too_long_is_refused(tmp_path: Path) -> None:
    with pytest.raises(OSError, match="too long"):
        local_socket.connect(tmp_path / ("x" * local_socket.MAX_PATH_BYTES))


def test_blank_variables_are_a_sound_volume() -> None:
    image = firmware.blank_variables()
    assert len(image) == firmware.SIZE == 540672
    assert image[40:44] == b"_FVH"
    words = [int.from_bytes(image[i : i + 2], "little") for i in range(0, 0x48, 2)]
    assert sum(words) & 0xFFFF == 0
    # Everything but the three headers is erased flash.
    assert image[0x64:0x41000].strip(b"\xff") == b""
    assert image[0x41020:].strip(b"\xff") == b""
