"""Uninstalling KVM Studio on Linux: the shared rules, plus what the helper did.

The helper takes back the rights given on ISO folders, and removes the
package itself after all this.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from ...config import Config
from ..common import uninstalling
from ..errors import BackendError
from ..protocol import Backend
from ..types import UninstallChoices as Choices
from ..types import UninstallPlan, UninstallReport
from . import helper_client
from .connection import LibvirtConnection
from .errors import facet

# Where the package installs the application.
PACKAGE_ROOT = Path("/opt/kvm-studio")
# The unit the helper removes the package in (ops/remove_package.py).
REMOVAL_UNIT = "kvm-studio-removal"


def _backend(conn: LibvirtConnection) -> Backend:
    from . import LinuxBackend  # the package imports this module

    return LinuxBackend(conn)


def plan(
    conn: LibvirtConnection, config: Config, settings_dir: Path | None = None
) -> UninstallPlan:
    return uninstalling.plan(_backend(conn), config, settings_dir, _helper_libraries())


def _helper_libraries() -> tuple[list[str], int]:
    try:
        known = helper_client.call("list_iso_libraries", {})
    except BackendError:
        return [], 0
    paths = [str(lib["path"]) for lib in known["libraries"] if lib["source"] == "user"]
    return paths, int(known["acl_entries"])


def _clear_iso_rights(remove_acls: bool) -> list[str]:
    return list(helper_client.call("clear_iso_libraries", {"remove_acls": remove_acls})["removed"])


def execute(
    conn: LibvirtConnection,
    config: Config,
    choices: Choices,
    plan_id: str,
    settings_dir: Path | None = None,
) -> UninstallReport:
    current = plan(conn, config, settings_dir)
    return uninstalling.execute(
        _backend(conn), config, choices, current, plan_id, settings_dir, _clear_iso_rights
    )


def installed_from_package() -> bool:
    return Path(__file__).resolve().is_relative_to(PACKAGE_ROOT)


def package_present() -> bool:
    """False once the package removal took the application files away."""
    return (PACKAGE_ROOT / "lib" / "kvmstudio" / "__init__.py").exists()


def package_command() -> str:
    """What to type in a terminal when the assistant cannot remove the package."""
    if Path("/var/lib/dpkg/info/kvm-studio.list").exists():
        return "sudo apt purge kvm-studio"
    if any(Path("/var/lib/pacman/local").glob("kvm-studio-[0-9]*")):
        return "sudo pacman -R kvm-studio"
    return "sudo dnf remove kvm-studio"


def removal_failed() -> bool:
    """The removal started by the helper ended, and the package is still there."""
    return unit_state(REMOVAL_UNIT) == "failed"


def unit_state(unit: str) -> str:
    """Of a unit the helper started: active, failed, inactive; "" without systemd."""
    argv = ["systemctl", "show", "--property=ActiveState", "--value", f"{unit}.service"]
    try:
        answer = subprocess.run(  # noqa: S603
            argv, capture_output=True, text=True, timeout=10, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return answer.stdout.strip()


@facet
class Uninstall:
    def __init__(self, conn: LibvirtConnection) -> None:
        self._conn = conn

    def plan(self, config: Config, settings_dir: Path | None = None) -> UninstallPlan:
        """What removing KVM Studio would delete and keep."""
        return plan(self._conn, config, settings_dir)

    def execute(
        self, config: Config, choices: Choices, plan_id: str, settings_dir: Path | None = None
    ) -> UninstallReport:
        """Delete what the plan said, if nothing changed since."""
        return execute(self._conn, config, choices, plan_id, settings_dir)

    def installed_from_package(self) -> bool:
        return installed_from_package()

    def package_present(self) -> bool:
        """False once the package removal took the application files away."""
        return package_present()

    def removal_failed(self) -> bool:
        """The package manager gave up: its journal says why."""
        return removal_failed()

    def package_command(self) -> str:
        """The same removal, by hand in a terminal."""
        return package_command()

    def remove_package(self) -> None:
        """Remove the package itself (asks for the password)."""
        helper_client.call("remove_package", {})
