"""Remove the kvm-studio package, at the end of the uninstall assistant.

No parameters: the package name is fixed here. The removal runs as a
transient systemd unit, outside this service, because removing the package
stops the helper itself.
"""

from __future__ import annotations

import contextlib
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ..config import HelperConfig
from ..errors import HelperError
from ..polkit import TOOL_ENV, Peer
from . import Runner, Task, expect_keys

ACTION = "org.kvmstudio.helper.remove-package"
PACKAGE = "kvm-studio"
UNIT = "kvm-studio-removal"
# Who installed the package, told by its own records: dnf and apt-get can both
# be present on one system.
DPKG_RECORD = Path("/var/lib/dpkg/info/kvm-studio.list")
PACMAN_RECORDS = Path("/var/lib/pacman/local")
# The automatic updates of Ubuntu hold the lock of apt for minutes.
APT_WAIT_S = 600


def which(name: str) -> str | None:
    return shutil.which(name, path=TOOL_ENV["PATH"])


def _removal() -> list[str]:
    if DPKG_RECORD.exists() and which("apt-get"):
        wait = f"DPkg::Lock::Timeout={APT_WAIT_S}"
        # purge: remove alone would leave the files of /etc and /var/lib.
        apt = ["apt-get", "-o", wait, "purge", "-y", PACKAGE]
        return ["--setenv=DEBIAN_FRONTEND=noninteractive", "--", *apt]
    if any(PACMAN_RECORDS.glob(f"{PACKAGE}-[0-9]*")) and which("pacman"):
        return ["--", "pacman", "-R", "--noconfirm", PACKAGE]
    if which("dnf"):
        return ["--", "dnf", "remove", "-y", PACKAGE]
    raise HelperError("failed", "dnf, apt-get and pacman were not found")


def prepare(params: Mapping[str, object], config: HelperConfig, peer: Peer) -> Task:
    expect_keys(params, set())
    command = _removal()

    def run(runner: Runner) -> dict[str, Any]:
        # A failed unit is kept, so that the assistant sees it: forget the last one.
        with contextlib.suppress(HelperError):
            runner(["systemctl", "reset-failed", f"{UNIT}.service"], ())
        runner(["systemd-run", f"--unit={UNIT}", "--quiet", *command], ())
        return {"unit": UNIT}

    return run
