"""Virtual machines found under a folder: where they go in the library, and
bringing their disks in."""

from __future__ import annotations

import os
import shutil
from collections.abc import Iterator
from pathlib import Path

from ...config import Config
from ...errors import ApiException
from ...paths import LIBRARY_DIRNAME, VMS_DIRNAME, is_strictly_within, library_root, resolve
from ...services.library import check_folder
from ..profiles import NicModel
from ..types import FoundVm, NetworkInfo, NicChoice, ScanMode
from . import qemu_img
from .disk_files import move_file

MAX_DEPTH = 8
MAX_FOLDERS = 5000


def checked_top(top_path: str) -> Path:
    if not os.path.isabs(top_path):
        raise ApiException(422, "files.not_absolute", f"{top_path} is not an absolute path")
    top = resolve(top_path)
    if not top.is_dir():
        raise ApiException(404, "files.no_folder", f"{top_path} is not a folder")
    return top


def walk(top: Path) -> Iterator[tuple[Path, list[str]]]:
    """(folder, names of its files) under top, within reasonable limits."""
    for visited, (current, dirs, names) in enumerate(os.walk(top)):
        if visited >= MAX_FOLDERS:
            return
        here = Path(current)
        depth = len(here.relative_to(top).parts)
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and depth < MAX_DEPTH)
        yield here, sorted(names)


def place(top: Path, directory: Path) -> tuple[str, str]:
    """Library folder and VM name of a folder of disks, from the tree under top."""
    parts = list(directory.relative_to(top).parts) if directory != top else []
    # A KVM-Studio tree inside: what lies under KVM-Studio/VM is the library.
    for i in range(len(parts) - 1):
        if parts[i] == LIBRARY_DIRNAME and parts[i + 1] == VMS_DIRNAME:
            parts = parts[i + 2 :]
            break
    if not parts:
        return "", ""
    return "/".join(parts[:-1]), parts[-1]


def target_dir(config: Config, item: FoundVm) -> Path:
    root = library_root(config)
    if root is None:
        raise ApiException(409, "library.no_location", "No VM location is configured")
    folder = check_folder(item.folder)
    target = resolve(root) / folder / item.name if folder else resolve(root) / item.name
    if not is_strictly_within(target, root):
        raise ApiException(403, "path.not_allowed", f"{target} is outside the library")
    return target


def bring_in(item: FoundVm, formats: list[str], mode: ScanMode, config: Config) -> list[str]:
    """Copy or move the disks into the VM's folder of the library; their new paths."""
    if mode == "keep":
        return item.disks
    target = target_dir(config, item)
    if target.exists():
        raise ApiException(409, "library.exists", f"{target} already exists")
    target.mkdir(parents=True)
    placed: list[str] = []
    try:
        for disk, fmt in zip(item.disks, formats, strict=True):
            dest = target / Path(disk).name
            if mode == "move":
                move_file(Path(disk), dest)
            else:
                qemu_img.convert(Path(disk), fmt, dest, fmt)
            placed.append(str(dest))
    except (qemu_img.QemuImgError, OSError) as exc:
        if mode == "move":
            for disk, done in zip(item.disks, placed, strict=False):
                move_file(Path(done), Path(disk))  # back where it was
        shutil.rmtree(target, ignore_errors=True)
        raise ApiException(500, "library.copy_failed", str(exc)) from exc
    return placed


def first_nic(networks: list[NetworkInfo], model: NicModel) -> list[NicChoice]:
    """One card on the NAT network, the choice the assistant makes for a first card.

    A VM rebuilt from its disks alone used to get none at all, and nothing said so.
    """
    if not networks:
        return []
    nat = next((n for n in networks if n.name == "kvmnet8"), None)
    nat = nat or next((n for n in networks if n.kind == "nat"), None) or networks[0]
    return [NicChoice(nat.name, model)]
