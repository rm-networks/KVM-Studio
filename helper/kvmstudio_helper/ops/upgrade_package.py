"""Upgrade the kvm-studio package from the repository the administrator added.

No parameters: the name of the package and the files of the repository are
fixed here, and the package manager checks the signature. Like the removal, it
runs in a unit of its own: the upgrade restarts this service.
"""

from __future__ import annotations

import contextlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ..config import HelperConfig
from ..errors import HelperError
from ..polkit import Peer
from . import Runner, Task, expect_keys
from .remove_package import APT_WAIT_S, DPKG_RECORD, PACKAGE, which

ACTION = "org.kvmstudio.helper.upgrade-package"
UNIT = "kvm-studio-upgrade"
APT_SOURCE = Path("/etc/apt/sources.list.d/kvm-studio.sources")
DNF_SOURCE = Path("/etc/yum.repos.d/kvm-studio.repo")


def _upgrade() -> list[str]:
    if DPKG_RECORD.exists() and APT_SOURCE.is_file() and (apt := which("apt-get")):
        wait = f"DPkg::Lock::Timeout={APT_WAIT_S}"
        # Only the list of this repository is read again, the others stay.
        lists = (
            f"{apt} -o {wait} -o Dir::Etc::sourcelist={APT_SOURCE}"
            " -o Dir::Etc::sourceparts=- -o APT::Get::List-Cleanup=0 update"
        )
        return [
            "--setenv=DEBIAN_FRONTEND=noninteractive",
            f"--property=ExecStartPre={lists}",
            "--",
            "apt-get", "-o", wait, "install", "--only-upgrade", "-y", PACKAGE,
        ]  # fmt: skip
    if DNF_SOURCE.is_file() and which("dnf"):
        return ["--", "dnf", "upgrade", "-y", "--refresh", "--repo=kvm-studio", PACKAGE]
    raise HelperError("no_repository", "The repository of KVM Studio is not set up")


def prepare(params: Mapping[str, object], config: HelperConfig, peer: Peer) -> Task:
    expect_keys(params, set())
    command = _upgrade()

    def run(runner: Runner) -> dict[str, Any]:
        with contextlib.suppress(HelperError):
            runner(["systemctl", "reset-failed", f"{UNIT}.service"], ())
        runner(["systemd-run", f"--unit={UNIT}", "--quiet", *command], ())
        return {"unit": UNIT}

    return run
