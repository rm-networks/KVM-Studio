"""Folders and disk images, for the Browse buttons of a web browser.

A browser cannot hand a path to the page: the backend lists the folders
instead. The owner sees the whole computer, as a file dialog would; a guest
of LAN sharing only the library and the ISO libraries (F-102).
"""

from __future__ import annotations

import os
import stat
import string
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from ..config import Config
from ..errors import ApiException
from ..paths import is_within, iso_roots, library_root, resolve

DISK_SUFFIXES = (".qcow2", ".raw", ".img")
IMAGE_SUFFIXES = (".iso", ".img")
# What File > Import reads.
APPLIANCE_SUFFIXES = (".ova", ".ovf", ".vmdk", ".vdi", ".vhd", ".vhdx", *DISK_SUFFIXES)
MAX_ENTRIES = 2000

# "file": any of them, to copy one to a VM.
Kind = Literal["disk", "image", "appliance", "file", "folder"]
_SUFFIXES: dict[str, tuple[str, ...]] = {
    "disk": DISK_SUFFIXES,
    "image": IMAGE_SUFFIXES,
    "appliance": APPLIANCE_SUFFIXES,
}


@dataclass(frozen=True, slots=True)
class Entry:
    name: str
    path: str
    folder: bool
    size: int


@dataclass(slots=True)
class Listing:
    path: str
    parent: str | None
    entries: list[Entry] = field(default_factory=list)
    places: list[tuple[str, str]] = field(default_factory=list)
    truncated: bool = False


def _places(config: Config, confined: bool) -> list[tuple[str, str]]:
    places: list[tuple[str, str]] = []
    if not confined:
        places.append(("home", str(Path.home())))
        places += [("drive", drive) for drive in _drives()]
    root = library_root(config)
    if root is not None and root.is_dir():
        places.append(("library", str(resolve(root))))
    places += [("iso", str(resolve(p))) for p in iso_roots(config) if p.is_dir()]
    return places


def _drives() -> list[str]:
    """The disks of a Windows computer, which has no folder above them."""
    if sys.platform != "win32":
        return []
    return [f"{letter}:\\" for letter in string.ascii_uppercase if os.path.isdir(f"{letter}:\\")]


def _hidden(entry: os.DirEntry[str]) -> bool:
    if sys.platform != "win32":
        return False
    return bool(
        entry.stat(follow_symlinks=False).st_file_attributes
        & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM)
    )


def _allowed(path: Path, config: Config, confined: bool) -> bool:
    if not confined:
        return True
    root = library_root(config)
    tops = [resolve(root)] if root is not None else []
    tops += [resolve(p) for p in iso_roots(config)]
    return any(is_within(path, top) for top in tops)


def listing(config: Config, path: str | None, kind: Kind, *, confined: bool) -> Listing:
    places = _places(config, confined)
    if not path:
        path = places[0][1] if places else Path.home().anchor
    if not os.path.isabs(path):
        raise ApiException(422, "files.not_absolute", f"{path} is not an absolute path")
    # Before anything touches the path a guest gave: see paths._on_another_computer.
    if not _allowed(Path(path), config, confined):
        raise ApiException(403, "path.not_allowed", f"{path} is outside the library")
    here = resolve(path)
    if not _allowed(here, config, confined):
        raise ApiException(403, "path.not_allowed", f"{path} is outside the library")
    if not here.is_dir():
        raise ApiException(404, "files.no_folder", f"{path} is not a folder")
    parent = here.parent if here.parent != here else None
    if parent is not None and not _allowed(parent, config, confined):
        parent = None
    result = Listing(str(here), str(parent) if parent else None, places=places)
    try:
        children = sorted(os.scandir(here), key=lambda e: e.name.casefold())
    except OSError as exc:
        raise ApiException(403, "files.unreadable", f"Cannot read {here}: {exc.strerror}") from exc
    for child in children:
        if child.name.startswith("."):
            continue
        try:
            if _hidden(child):
                continue
            is_dir = child.is_dir()
            is_file = (
                kind != "folder"
                and child.is_file()
                and child.name.lower().endswith(_SUFFIXES.get(kind, ("",)))
            )
            size = child.stat().st_size if is_file else 0
        except OSError:
            continue
        if is_dir or is_file:
            if len(result.entries) >= MAX_ENTRIES:
                result.truncated = True
                break
            result.entries.append(Entry(child.name, str(here / child.name), is_dir, size))
    return result
