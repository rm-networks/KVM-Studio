"""Upgrade the kvm-studio package from its repository.

No parameters: the name of the package and the files of the repository are
fixed here, and the package manager checks the signature. Where dnf installed the
package from a file, the repository is added first, as docs/INSTALL.md says to. Like the removal, it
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
# The file packaging/repository.sh publishes.
SITE = "https://rm-networks.github.io/KVM-Studio"
DNF_REPOSITORY = f"""[kvm-studio]
name=KVM Studio
baseurl={SITE}/rpm
enabled=1
gpgcheck=1
repo_gpgcheck=1
gpgkey={SITE}/kvm-studio.asc
"""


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
    if not DPKG_RECORD.exists() and which("dnf"):
        return ["--", "dnf", "upgrade", "-y", "--refresh", "--repo=kvm-studio", PACKAGE]
    raise HelperError("no_repository", "The repository of KVM Studio is not set up")


def _add_repository(runner: Runner) -> None:
    """For a package dnf installed from a file; nothing where the repository is known."""
    if DPKG_RECORD.exists() or DNF_SOURCE.exists():
        return
    # Fails, and nothing is written, when the package is not one of rpm.
    runner(["rpm", "-q", "--quiet", PACKAGE], ())
    with DNF_SOURCE.open("x", encoding="ascii") as file:
        file.write(DNF_REPOSITORY)
    DNF_SOURCE.chmod(0o644)


def prepare(params: Mapping[str, object], config: HelperConfig, peer: Peer) -> Task:
    expect_keys(params, set())
    command = _upgrade()

    def run(runner: Runner) -> dict[str, Any]:
        _add_repository(runner)
        with contextlib.suppress(HelperError):
            runner(["systemctl", "reset-failed", f"{UNIT}.service"], ())
        runner(["systemd-run", f"--unit={UNIT}", "--quiet", *command], ())
        return {"unit": UNIT}

    return run
