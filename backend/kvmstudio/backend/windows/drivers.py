"""The free drivers some functions need: their own installer, from their own site.

Npcap may not be shipped with another program nor installed without its windows, so
this only spares the person the search: the file is checked against the hash written
here, then its installer opens and the person goes through it.
"""

from __future__ import annotations

import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..errors import BackendError, Failed, NotFound
from ..types import DriverName
from . import wire
from .updates import save

if TYPE_CHECKING:
    from ...services.tasks import Task


def _usbdk() -> None:
    if sys.platform == "win32":
        from .usbdk import available

        available()


@dataclass(frozen=True, slots=True)
class Driver:
    url: str
    sha256: str
    # Raises while it is missing.
    check: Callable[[], object]


DRIVERS: dict[DriverName, Driver] = {
    "npcap": Driver(
        "https://npcap.com/dist/npcap-1.90.exe",
        "682b57e1c05ef375931975c9d6ded40888f4bfdf9f4b11571e654f962f1199b6",
        wire.available,
    ),
    "usbdk": Driver(
        "https://github.com/daynix/UsbDk/releases/download/v1.00-22/UsbDk_1.0.22_x64.msi",
        "91f6f695e1e13c656024e6d3b55620bf08d8835ef05ee0496935ba6bb62466a5",
        _usbdk,
    ),
}


def _run(installer: Path) -> int:
    if sys.platform != "win32":
        raise Failed("driver.not_installed", "only on Windows")
    from .win32 import run_as_administrator, system_program

    if installer.suffix == ".msi":
        return run_as_administrator(system_program("msiexec.exe"), f'/i "{installer}"')
    return run_as_administrator(installer, "")


def install(name: DriverName) -> Callable[[Task], dict[str, Any]]:
    driver = DRIVERS.get(name)
    if driver is None:
        raise NotFound("driver.unknown", name)

    def work(task: Task) -> dict[str, Any]:
        with tempfile.TemporaryDirectory(prefix="kvmstudio-", ignore_cleanup_errors=True) as tmp:
            file = Path(tmp) / driver.url.rsplit("/", 1)[-1]
            save(driver.url, file, driver.sha256, task)
            task.enter("installing")
            code = _run(file)
        try:
            driver.check()
        except BackendError as exc:
            # Closed before its end, most often.
            raise Failed("driver.not_installed", f"{file.name}: {code}") from exc
        return {"driver": name}

    return work
