"""Rules that protect the host and keep a LAN guest inside the library.

They belong to the core. A backend applies them at the moment it is about to
use a file, so that nothing outside the library is even opened for a guest,
but it never decides them: each rule here raises the error the interface
shows (403), with its message.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Literal

from .config import Config
from .errors import ApiException
from .paths import in_iso_library, in_library


def _refuse(message: str, code: str = "path.not_allowed") -> ApiException:
    return ApiException(403, code, message)


def inside_library(path: str | Path, config: Config, message: str) -> None:
    """Only files of the library: disks KVM Studio may resize, clone or delete."""
    if not in_library(path, config):
        raise _refuse(message)


def iso_from_a_library(path: str | Path, config: Config, shown: str | Path) -> None:
    """ISO images come from the declared libraries only."""
    if not in_iso_library(path, config):
        raise _refuse(f"{shown} is not in an ISO library")


def existing_disk(
    source: Path,
    config: Config,
    mode: Literal["in_place", "copy", "move"],
    *,
    confined: bool,
    shown: str,
) -> None:
    """A guest uses a disk of the library, or copies one out of an ISO library."""
    in_iso = in_iso_library(source, config)
    if confined and not (in_library(source, config) or (in_iso and mode == "copy")):
        raise _refuse(f"{shown} is outside the library")


def chain_stop(config: Config, *, confined: bool) -> Callable[[Path], bool] | None:
    """For a guest, the walk down a backing chain stops at the first file outside."""
    return (lambda p: not in_library(p, config)) if confined else None


def backing_chain(path: Path, chain: Iterable[str], config: Config, *, confined: bool) -> None:
    """For a guest, every file of a backing chain must be in the library."""
    if confined and any(not in_library(p, config) for p in chain):
        raise _refuse(f"the backing files of {path} are outside the library")


def not_another_vms(path: Path, owners: set[str], uuid: str | None = None) -> None:
    """For a guest: the disk of a VM other than uuid is refused."""
    if owners - ({uuid} if uuid else set()):
        raise _refuse(f"{path} is a disk of another virtual machine", "disk.in_use")
