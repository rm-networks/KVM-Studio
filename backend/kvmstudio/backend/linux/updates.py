"""Updating KVM Studio on Linux: with the package manager, from its repository."""

from __future__ import annotations

import shutil
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from ..errors import Failed
from . import helper_client
from .uninstall import installed_from_package, unit_state

if TYPE_CHECKING:
    from ...services.tasks import Task

# The unit the helper upgrades the package in (ops/upgrade_package.py).
UNIT = "kvm-studio-upgrade"
APT_SOURCE = Path("/etc/apt/sources.list.d/kvm-studio.sources")
DNF_SOURCE = Path("/etc/yum.repos.d/kvm-studio.repo")
DPKG_RECORD = Path("/var/lib/dpkg/info/kvm-studio.list")
# A system made of images: rpm-ostree, not dnf, installs there.
IMAGE_MARK = Path("/run/ostree-booted")
PACMAN_RECORDS = Path("/var/lib/pacman/local")
WAIT_S = 900


def _from_a_file() -> bool:
    """dnf installed the package from a file: the helper adds the repository first."""
    if not installed_from_package() or DNF_SOURCE.exists() or IMAGE_MARK.exists():
        return False
    others = DPKG_RECORD.exists() or any(PACMAN_RECORDS.glob("kvm-studio-[0-9]*"))
    return not others and shutil.which("dnf") is not None


def way() -> Literal["repository", "new_repository", "page"]:
    """pacman is left to the person: it upgrades the whole system or nothing."""
    known = (DPKG_RECORD.exists() and APT_SOURCE.is_file()) or DNF_SOURCE.is_file()
    if known and installed_from_package():
        return "repository"
    return "new_repository" if _from_a_file() else "page"


def command() -> str:
    """What to type in a terminal, for who has the repository or would rather do it."""
    if not installed_from_package():
        return ""
    if any(PACMAN_RECORDS.glob("kvm-studio-[0-9]*")):
        return "sudo pacman -Syu"
    if way() != "repository":
        return ""
    if DPKG_RECORD.exists():
        return "sudo apt update && sudo apt install --only-upgrade kvm-studio"
    return "sudo dnf upgrade --refresh kvm-studio"


def progress() -> Literal["", "running", "failed"]:
    state = unit_state(UNIT)
    if state in ("active", "activating"):
        return "running"
    return "failed" if state == "failed" else ""


def update(task: Task) -> dict[str, Any]:
    """Followed to its end: the upgrade goes on by itself if KVM Studio is closed."""
    helper_client.call("upgrade_package", {})
    end = time.monotonic() + WAIT_S
    while (state := progress()) == "running" and time.monotonic() < end:
        time.sleep(1)
    if state == "failed":
        raise Failed("update.failed", f"journalctl -u {UNIT}")
    return {"restart": True}
