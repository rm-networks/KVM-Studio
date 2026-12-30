"""The backend (web server, libvirt and its event loop) in a child process.

libvirt's event loop runs on GLib's default main context, which Qt also uses
when it is built with GLib support: in one process, the libvirt thread ends up
dispatching Qt timers and the window crashes. Keeping the window (or the tray
icon) alone in the main process and everything libvirt in a child avoids that.

The child prints "READY <port>" once it listens on 127.0.0.1, and exits when
its standard input closes, so it never outlives the parent.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Literal, TextIO

from ..i18n import set_language, t
from ..startup import name_process
from .restart import RESTART_EXIT

READY_PREFIX = "READY "
# A console program started by a window must not open a console on Windows.
NO_WINDOW: int = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# Long: an antivirus reads every file of the program the first time, and two minutes were
# not enough on a slow disk. A process that ends is noticed at once.
START_TIMEOUT = 300.0
# Missing for that long, the program was removed.
PROGRAM = Path(__file__).resolve()
GONE_AFTER_S = 10.0
TOKEN_ENV = "KVMSTUDIO_TOKEN"  # noqa: S105 (a variable name, not a secret)


class BackendError(Exception):
    pass


def _relay(stream: TextIO) -> None:
    for line in stream:
        sys.stderr.write(line)
        sys.stderr.flush()


def _read_until_ready(stream: TextIO, lines: queue.SimpleQueue[str]) -> None:
    """Each line up to the one that says READY, or "" when the child ended."""
    line = "-"
    while line and not line.startswith(READY_PREFIX):
        line = stream.readline()
        lines.put(line)


class BackendProcess:
    def __init__(
        self, config_path: Path, mode: Literal["desktop", "web"], token: str, port: int = 0
    ) -> None:
        self._args = [
            sys.executable,
            "-P",  # never the current directory on sys.path
            "-m",
            "kvmstudio.shell.backend_process",
            "--config",
            str(config_path),
            "--mode",
            mode,
            "--port",
            str(port),
        ]
        self._token = token
        self._proc: subprocess.Popen[str] | None = None
        self._relay: threading.Thread | None = None
        self._last_code: int | None = None
        self.port = 0
        # The uninstall assistant stays to say how it went.
        self.outlives_package = False
        self._missing_since: float | None = None

    def start(self, timeout: float = START_TIMEOUT) -> int:
        env = {**os.environ, TOKEN_ENV: self._token, "PYTHONUTF8": "1"}
        self._proc = subprocess.Popen(  # noqa: S603
            self._args,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            # Relayed to sys.stderr, where the startup error window reads it.
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env=env,
            creationflags=NO_WINDOW,
        )
        if self._proc.stdout is None or self._proc.stderr is None:
            raise BackendError("no pipe to the backend process")
        self._relay = threading.Thread(target=_relay, args=(self._proc.stderr,), daemon=True)
        self._relay.start()
        # Read in a thread: Windows cannot wait for a pipe and a delay at once.
        lines: queue.SimpleQueue[str] = queue.SimpleQueue()
        threading.Thread(
            target=_read_until_ready, args=(self._proc.stdout, lines), daemon=True
        ).start()
        deadline = time.monotonic() + timeout
        with contextlib.suppress(queue.Empty):
            while line := lines.get(timeout=max(0.0, deadline - time.monotonic())):
                if line.startswith(READY_PREFIX):
                    self.port = int(line[len(READY_PREFIX) :])
                    return self.port
                sys.stdout.write(line)  # messages printed before READY
        self.stop()
        if self._relay is not None:
            self._relay.join(timeout=2)  # its last messages, before ours
        raise BackendError(t("cli.backend_failed"))

    def alive(self) -> bool:
        if self._proc is None or self._proc.poll() is not None:
            return False
        return self.outlives_package or not self._removed()

    def _removed(self) -> bool:
        """KVM Studio was uninstalled: a window left open would only show errors."""
        if PROGRAM.exists():
            self._missing_since = None
            return False
        now = time.monotonic()
        if self._missing_since is None:
            self._missing_since = now
        # An upgrade takes the files away for a moment.
        return now - self._missing_since > GONE_AFTER_S

    @property
    def returncode(self) -> int | None:
        return self._proc.poll() if self._proc is not None else self._last_code

    def wants_restart(self) -> bool:
        return self.returncode == RESTART_EXIT

    def stop(self) -> None:
        proc = self._proc
        if proc is None:
            return
        if proc.stdin is not None:
            with contextlib.suppress(OSError):
                proc.stdin.close()  # the child exits when its stdin closes
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        self._last_code = proc.returncode
        self._proc = None


class Stop:
    """What ends the backend: its parent gone, or a signal.

    A signal that comes just before the wait is only seen at the next turn of the
    interpreter, and its handler may find the lock of the event taken by the wait it
    interrupts. So the handler takes no lock, and the wait looks up from time to time.
    """

    PAUSE_S = 0.5

    def __init__(self) -> None:
        self._gone = threading.Event()
        self._signalled = False
        signal.signal(signal.SIGTERM, self._on_signal)

    def _on_signal(self, *_: object) -> None:
        self._signalled = True

    def parent_gone(self) -> None:
        self._gone.set()

    def wait(self) -> None:
        while not self._signalled and not self._gone.wait(self.PAUSE_S):
            pass


def _serve(config_path: Path, mode: Literal["desktop", "web"], port: int) -> int:
    # Heavy imports only here, in the child.
    from ..app import create_app
    from ..backend.select import open_backend
    from ..config import ConfigError, load_config
    from ..frontend import find_frontend_dir
    from ..services import journal
    from ..services.scheduled import take_over
    from .server import BackgroundServer, PortInUseError, bind_loopback
    from .sharing import SharingError, close_leftover_port, start_sharing, stop_sharing

    token = os.environ.get(TOKEN_ENV)
    if not token:
        print(f"{TOKEN_ENV} is not set", file=sys.stderr)
        return 2
    try:
        config = load_config(config_path)
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2
    set_language(config.ui.language)
    journal.keep()
    try:
        sock = bind_loopback(port)
    except PortInUseError as exc:
        print(t("cli.port_in_use", error=exc), file=sys.stderr)
        return 1
    lan = sharing = problem = None
    if config.web.share_on_lan:
        try:
            lan, sharing = start_sharing(config)
        except SharingError as exc:
            print(exc, file=sys.stderr)
            if mode == "web":
                sock.close()
                return 2
            # The window still opens, and its Preferences tell why.
            problem = str(exc)
    else:
        threading.Thread(target=close_leftover_port, daemon=True).start()
    if sys.platform == "win32":
        take_over()
    backend = open_backend(config)

    def request_restart() -> None:
        # Let the HTTP answer leave first; the parent sees the status and restarts.
        threading.Timer(0.3, os._exit, args=(RESTART_EXIT,)).start()

    app = create_app(
        config,
        backend,
        token,
        mode=mode,
        frontend_dir=find_frontend_dir(),
        config_path=config_path,
        on_restart=request_restart,
        sharing=sharing,
        sharing_problem=problem,
    )
    server = BackgroundServer(app, sock, lan)
    server.start()
    # Exit when the parent closes our stdin (or dies). A logout or a kill sends
    # SIGTERM: the same clean stop, the sharing port closed.
    stop = Stop()
    print(f"{READY_PREFIX}{server.port}", flush=True)

    def watch_stdin() -> None:
        try:
            while sys.stdin.read(4096):
                pass
        finally:
            stop.parent_gone()

    threading.Thread(target=watch_stdin, daemon=True).start()
    try:
        stop.wait()
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
        backend.close()
        if sharing is not None:
            stop_sharing(sharing)
    return 0


def main() -> int:
    name_process()
    parser = argparse.ArgumentParser(prog="kvmstudio-backend")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--mode", choices=["desktop", "web"], required=True)
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    return _serve(args.config, args.mode, args.port)


if __name__ == "__main__":
    sys.exit(main())
