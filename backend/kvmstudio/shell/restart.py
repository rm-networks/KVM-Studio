"""Restarting KVM Studio in place, after an update or another interface mode."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from ..config import Config, ConfigError, load_config

# Exit status of the backend child meaning "please restart the whole app".
RESTART_EXIT = 75


def restart_argv(argv: list[str]) -> list[str]:
    """Arguments for the new process: same options, but the mode comes from the config."""
    kept: list[str] = []
    skip = False
    for arg in argv:
        if skip:
            skip = False
            continue
        if arg == "--mode":
            skip = True
            continue
        if arg.startswith("--mode="):
            continue
        kept.append(arg)
    return kept


def mode_chosen(config: Config, path: Path | None) -> bool:
    """Whether Preferences asked for another mode since the start."""
    try:
        return load_config(path).interface.mode != config.interface.mode
    except ConfigError:
        return False


def exec_restart(*, keep_mode: bool = False) -> None:
    """Replace the current process with a fresh KVM Studio (never returns).

    The mode of the command line stays when nobody chose another one: after an
    update, a computer without a screen has to come back in web mode.
    """
    sys.stdout.flush()
    sys.stderr.flush()
    given = sys.argv[1:] if keep_mode else restart_argv(sys.argv[1:])
    args = [sys.executable, "-P", "-m", "kvmstudio", *given]
    if sys.platform == "win32":
        # execv there starts another process anyway, and splits paths with spaces.
        subprocess.Popen(args)  # noqa: S603
        os._exit(0)
    os.execv(sys.executable, args)  # noqa: S606
