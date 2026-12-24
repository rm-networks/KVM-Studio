"""The timer of the session that starts `kvm-studio --scheduled` (systemd)."""

from __future__ import annotations

import shutil
import subprocess

from .uninstall import installed_from_package

UNIT = "kvm-studio-scheduled.timer"
TIMEOUT = 15


def enable(wanted: bool) -> None:
    """Best effort: without systemd, or run from its sources, KVM Studio must be open."""
    systemctl = shutil.which("systemctl")
    if systemctl is None or not installed_from_package():
        return
    if _systemctl(systemctl, "is-enabled", "--quiet") != wanted:
        _systemctl(systemctl, "enable" if wanted else "disable", "--now", "--quiet")


def _systemctl(systemctl: str, action: str, *options: str) -> bool:
    try:
        done = subprocess.run(  # noqa: S603
            [systemctl, "--user", action, *options, UNIT],
            capture_output=True,
            timeout=TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0
