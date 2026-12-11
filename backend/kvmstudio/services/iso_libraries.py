"""ISO libraries are declared to the backend, then written to config.toml.

The backend checks the folder and may keep its own list: only folders it
knows can have their rights fixed. When removing one, it takes back the
rights it granted there. When it keeps no list (running from the sources),
the library is only written to config.toml.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from ..backend import Backend
from ..config import Config, IsoLibrary, save_config
from ..errors import ApiException


@dataclass(slots=True)
class Change:
    config: Config
    declared: bool = True
    removed_acls: list[str] = field(default_factory=list)


def _same(a: Path, b: Path) -> bool:
    return os.path.normpath(a) == os.path.normpath(b)


def declared_paths(backend: Backend) -> list[str] | None:
    """Folders whose rights may be fixed, None when the backend keeps no list."""
    return backend.isos.declared_libraries()


def _save(config: Config, config_path: Path | None) -> None:
    if config_path is not None:
        save_config(config, config_path)


def add(
    backend: Backend,
    config: Config,
    config_path: Path | None,
    name: str,
    path: Path,
    recursive: bool,
) -> Change:
    if not path.is_absolute() or not path.is_dir():
        raise ApiException(422, "prefs.iso_missing", f"{path} is not a folder")
    checked = backend.isos.declare_library(path)
    declared = checked is not None
    folder = checked if checked is not None else path.resolve()
    libraries = [lib for lib in config.iso_libraries if not _same(lib.path, folder)]
    known = next((lib for lib in config.iso_libraries if _same(lib.path, folder)), None)
    entry = IsoLibrary(
        name=name,
        path=folder,
        recursive=recursive,
        extensions=known.extensions if known else [".iso", ".img"],
    )
    new = config.model_copy(update={"iso_libraries": [*libraries, entry]})
    _save(new, config_path)
    return Change(new, declared)


def remove(backend: Backend, config: Config, config_path: Path | None, path: Path) -> Change:
    removed = backend.isos.withdraw_library(path)
    libraries = [lib for lib in config.iso_libraries if not _same(lib.path, path)]
    new = config.model_copy(update={"iso_libraries": libraries})
    _save(new, config_path)
    return Change(new, removed_acls=removed)


def _folders(config: Config) -> list[str]:
    return sorted(os.path.normpath(lib.path) for lib in config.iso_libraries)


def same_folders(old: Config, new: Config) -> bool:
    """Saving Preferences may rename a library, not add or remove one."""
    return _folders(old) == _folders(new)
