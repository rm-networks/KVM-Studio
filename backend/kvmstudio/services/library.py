"""Library folders that are real folders on disk (spec 6.1.1).

Layout: <location>/KVM-Studio/VM/<folders>/<VM folder>/<disks>.

Each VM's folder is also written in its <metadata>, so the tree can be rebuilt
when files were moved by hand. KVM Studio then reports the gap ("drift") and
never fixes it on its own.

VMs whose disks live outside the library (created in virt-manager, say) are
never moved automatically: their folder is only a note in <metadata>.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import sys
import threading
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from ..backend import Backend, BackendError
from ..backend.types import KeptFile, VmDeletion, VmFiles
from ..config import Config
from ..errors import ApiException
from ..names import is_file_name
from ..paths import (
    LIBRARY_KEY,
    in_iso_library,
    in_library,
    is_strictly_within,
    library_root,
    noted_root,
    rebased,
    resolve,
)
from . import folder_order
from .deletion import plan_files, used_elsewhere

MAX_DEPTH = 8

Drift = Literal["missing_files", "folder_mismatch"]
# Where a VM's disk files are: in its own folder of the library, loose in the
# library (a folder shared with other files), outside the library, or none.
Files = Literal["own", "loose", "outside", "none"]

# Moves and deletions touch several files: one at a time.
_lock = threading.Lock()


@dataclass(frozen=True, slots=True)
class Placement:
    folder: str  # relative path inside the library, "" for the top level
    managed: bool  # files inside the library root
    vm_dir: Path | None
    drift: tuple[Drift, ...]
    files: Files = "none"


# Validation


def check_folder(folder: str) -> str:
    """Normalise a relative folder path ("" is the top level) or raise 422."""
    folder = folder.strip("/")
    if folder == "":
        return ""
    parts = folder.split("/")
    if len(parts) > MAX_DEPTH or not all(is_file_name(p) for p in parts):
        raise ApiException(422, "library.invalid_name", f"invalid folder name: {folder}")
    return "/".join(parts)


def _require_root(config: Config) -> Path:
    root = library_root(config)
    if root is None:
        raise ApiException(409, "library.no_location", "No VM location is configured")
    return root


def _folder_dir(root: Path, folder: str) -> Path:
    path = root / folder if folder else root
    # check_folder already refuses "..", this guards against symlinked folders.
    if folder and not is_strictly_within(path, root):
        raise ApiException(403, "path.not_allowed", f"{folder} is outside the library")
    return path


# Placement


def _file_disks(record: VmFiles) -> list[str]:
    return [
        d.path for d in record.disks if d.path and d.source_type == "file" and d.device == "disk"
    ]


def _candidate(record: VmFiles, config: Config) -> Path | None:
    """Folder holding the VM's first disk, when that disk is inside the library."""
    root = library_root(config)
    if root is None:
        return None
    inside = [p for p in _file_disks(record) if in_library(p, config)]
    return resolve(inside[0]).parent if inside else None


def _own_folder(candidate: Path, root: Path, shared: bool) -> bool:
    """A VM folder holds one VM's files and nothing else: no subfolder, no other VM."""
    if shared or not is_strictly_within(candidate, root):
        return False
    try:
        return not any(child.is_dir() for child in candidate.iterdir())
    except OSError:
        return True  # moved away by hand: it was a VM folder, see drift


def _noted_folder(record: VmFiles, root: Path) -> str | None:
    """The folder note, if it was written under this library root."""
    values = record.metadata
    meta = values.get("folder")
    if meta is None:
        return None
    noted = values.get(LIBRARY_KEY)
    if noted is not None:
        return meta if noted == str(resolve(root)) else None
    # Written before the root was noted: believed if that folder exists here.
    return meta if meta and (root / meta).is_dir() else None


def _rel(path: Path, root: Path) -> str:
    rel = path.relative_to(resolve(root))
    return "" if str(rel) == "." else rel.as_posix()


def placements(records: Sequence[VmFiles], config: Config) -> list[Placement]:
    """Placement of each VM; all of them are needed to spot shared folders."""
    root = library_root(config)
    candidates = [_candidate(record, config) for record in records]
    counts = Counter(c for c in candidates if c is not None)
    result = []
    for record, candidate in zip(records, candidates, strict=True):
        meta = record.metadata.get("folder")
        disks = _file_disks(record)
        missing = any(not Path(p).exists() for p in disks)
        drift: list[Drift] = ["missing_files"] if missing else []
        outside = any(not in_library(p, config) for p in disks)
        if root is None or candidate is None:
            files: Files = "outside" if outside else "none"
            result.append(Placement(meta or "", False, None, tuple(drift), files))
            continue
        meta = _noted_folder(record, root)
        if not _own_folder(candidate, root, counts[candidate] > 1):
            # Loose files in a library folder: shown there, never moved as a block.
            folder = meta if meta is not None else _rel(candidate, root)
            files = "outside" if outside else "loose"
            result.append(Placement(folder, False, None, tuple(drift), files))
            continue
        actual = _rel(candidate.parent, root)
        if meta is not None and meta != actual:
            drift.append("folder_mismatch")
        # Files moved by hand: the XML points to the old place, trust the note.
        folder = meta if missing and meta is not None else actual
        files = "outside" if outside else "own"
        result.append(Placement(folder, True, candidate, tuple(drift), files))
    return result


def placement(record: VmFiles, config: Config, others: Iterable[VmFiles] = ()) -> Placement:
    return placements([record, *others], config)[0]


# Folders


def list_folders(config: Config, placements: Iterable[Placement]) -> list[str]:
    placements = list(placements)
    folders: set[str] = {p.folder for p in placements if p.folder}
    root = library_root(config)
    if root is not None and root.is_dir():
        vm_dirs = {p.vm_dir for p in placements if p.vm_dir is not None}
        base = resolve(root)
        for current, dirs, _files in os.walk(base):
            here = Path(current)
            keep = []
            for name in sorted(dirs):
                child = here / name
                if name.startswith(".") or child.is_symlink() or child in vm_dirs:
                    continue
                keep.append(name)
                folders.add(child.relative_to(base).as_posix())
            dirs[:] = keep
    # Parents of nested virtual folders exist too.
    for folder in list(folders):
        parts = folder.split("/")
        folders.update("/".join(parts[:i]) for i in range(1, len(parts)))
    return sorted(folders, key=str.casefold)


def open_folder(config: Config, folder: str) -> Path:
    """Show a folder of the library in the file manager of the desktop."""
    path = resolve(_folder_dir(_require_root(config), check_folder(folder)))
    if not path.is_dir():
        raise ApiException(404, "library.gone", f"{folder} does not exist")
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606 (a folder of the library, checked above)
        return path
    try:
        # xdg-open hands the folder to the file manager and returns.
        subprocess.run(  # noqa: S603
            ["xdg-open", str(path)],  # noqa: S607
            check=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ApiException(500, "library.open_failed", f"xdg-open: {exc}") from exc
    return path


def create_folder(config: Config, folder: str) -> str:
    folder = check_folder(folder)
    if not folder:
        raise ApiException(422, "library.invalid_name", "empty folder name")
    root = _require_root(config)
    with _lock:
        root.mkdir(parents=True, exist_ok=True)
        path = _folder_dir(root, folder)
        if path.exists():
            raise ApiException(409, "library.exists", f"{folder} already exists")
        path.mkdir(parents=True)
    return folder


def _snapshot(backend: Backend) -> list[VmFiles]:
    """Every VM, as its next start will see it."""
    return backend.vms.files()


def _in_subtree(folder: str, top: str) -> bool:
    return folder == top or folder.startswith(top + "/")


@dataclass(slots=True)
class _Move:
    record: VmFiles
    old_dir: Path
    new_dir: Path


def _dependents(
    backend: Backend,
    target_dirs: list[Path],
    others: list[VmFiles],
    config: Config,
    files: Iterable[Path] = (),
) -> list[str]:
    """Images outside the moved folders (or files) that use something in them as backing."""
    files = set(files)
    storage = backend.storage

    def moved(path: Path) -> bool:
        return path in files or any(path.is_relative_to(d) for d in target_dirs)

    used_by: list[str] = []
    for other in others:
        for disk in other.disks:
            if not disk.path:
                continue
            chain = storage.backing_files(Path(disk.path), disk.format) or list(disk.backing_paths)
            if any(moved(resolve(b)) for b in chain):
                used_by.append(disk.path)
    root = library_root(config)
    if root is not None and root.is_dir():
        for image in resolve(root).rglob("*"):
            if moved(image):
                continue
            if image.is_file() and storage.format_from_name(image) == "qcow2":
                chain = storage.backing_files(image, "qcow2") or []
                if any(moved(resolve(b)) for b in chain):
                    used_by.append(str(image))
    return sorted(set(used_by))


def _rebase_internal_chains(backend: Backend, moves: list[_Move]) -> None:
    """Overlays whose backing file moved with them get the new absolute path."""
    storage = backend.storage
    for move in moves:
        for disk in move.record.disks:
            if not disk.path or disk.source_type != "file" or disk.device != "disk":
                continue
            overlay = Path(rebased(disk.path, move.old_dir, move.new_dir))
            if not overlay.exists() or disk.format != "qcow2":
                continue
            info = storage.image_info(overlay, "qcow2")
            if info is None:
                continue
            backing = info.get("backing-filename")
            # Relative backing names still work once the whole folder moved.
            if not backing or not os.path.isabs(backing):
                continue
            new_backing = Path(rebased(backing, move.old_dir, move.new_dir))
            if new_backing != Path(backing):
                storage.rebase_unsafe(overlay, new_backing, info.get("backing-filename-format"))


def set_folder(backend: Backend, uuid: str, folder: str, config: Config) -> None:
    """Note the VM's folder, with the library root it is relative to."""
    backend.vms.set_metadata(uuid, folder=folder, **{LIBRARY_KEY: noted_root(config)})


def _apply_moves(
    backend: Backend, config: Config, moves: list[_Move], folders: dict[str, str]
) -> None:
    for move in moves:
        backend.vms.rebase_files(move.record.uuid, move.old_dir, move.new_dir)
    for uuid, folder in folders.items():
        set_folder(backend, uuid, folder, config)


def rename_folder(backend: Backend, config: Config, folder: str, new_name: str) -> str:
    folder = check_folder(folder)
    if not folder or "/" in new_name or not is_file_name(new_name):
        raise ApiException(422, "library.invalid_name", f"invalid folder name: {new_name}")
    parent = folder.rpartition("/")[0]
    target = _relocate(backend, config, folder, f"{parent}/{new_name}" if parent else new_name)
    folder_order.moved(folder, target)
    return target


@dataclass(slots=True)
class FolderMovePlan:
    folder: str
    target: str
    vms: list[str]
    running: list[str]
    blockers: list[str]


def _move_target(config: Config, folder: str, parent: str) -> str:
    folder, parent = check_folder(folder), check_folder(parent)
    if not folder:
        raise ApiException(422, "library.invalid_name", "the top level cannot move")
    if _in_subtree(parent, folder):
        raise ApiException(409, "library.into_itself", f"{folder} cannot go inside itself")
    target = f"{parent}/{folder.rpartition('/')[2]}" if parent else folder.rpartition("/")[2]
    if len(target.split("/")) > MAX_DEPTH:
        raise ApiException(422, "library.too_deep", f"{target} is nested too deep")
    return target


def plan_folder_move(backend: Backend, config: Config, folder: str, parent: str) -> FolderMovePlan:
    """What moving a folder under another one takes, for the confirmation."""
    target = _move_target(config, folder, parent)
    folder = check_folder(folder)
    root = _require_root(config)
    domains = _snapshot(backend)
    places = placements(domains, config)
    inside = [(r, p) for r, p in zip(domains, places, strict=True) if _in_subtree(p.folder, folder)]
    members = {r.uuid for r, _p in inside}
    others = [r for r in domains if r.uuid not in members]
    old_dir = _folder_dir(root, folder)
    blockers = _dependents(backend, [resolve(old_dir)], others, config) if old_dir.is_dir() else []
    return FolderMovePlan(
        folder=folder,
        target=target,
        vms=sorted((r.name for r, _p in inside), key=str.casefold),
        running=sorted((r.name for r, _p in inside if r.active), key=str.casefold),
        blockers=blockers,
    )


def move_folder(
    backend: Backend, config: Config, folder: str, parent: str, before: str | None = None
) -> str:
    """Move a folder (with its VMs and subfolders) under another folder."""
    target = _move_target(config, folder, parent)
    folder = check_folder(folder)
    if target != folder:
        _relocate(backend, config, folder, target)
        folder_order.moved(folder, target)
    folder_order.place(check_folder(parent), target.rpartition("/")[2], before)
    return target


def _no_snapshots(backend: Backend, records: list[VmFiles]) -> None:
    """Snapshots keep the old disk paths: such VMs do not move."""
    if names := sorted(r.name for r in records if backend.vms.snapshot_count(r.uuid) > 0):
        raise ApiException(
            409,
            "library.has_snapshots",
            "Delete their snapshots before moving: " + ", ".join(names),
        )


def _relocate(backend: Backend, config: Config, folder: str, target: str) -> str:
    """Rename or move a folder on disk and in the VMs: VMs off, no linked clone outside."""
    root = _require_root(config)
    with _lock:
        domains = _snapshot(backend)
        places = placements(domains, config)
        inside = [(r, p) for r, p in zip(domains, places, strict=True)]
        inside = [d for d in inside if _in_subtree(d[1].folder, folder)]
        running = [r.name for r, _p in inside if r.active]
        if running:
            raise ApiException(
                409, "library.vms_running", "Power off first: " + ", ".join(sorted(running))
            )
        _no_snapshots(backend, [r for r, p in inside if p.managed])
        old_dir, new_dir = _folder_dir(root, folder), _folder_dir(root, target)
        if new_dir.exists():
            raise ApiException(409, "library.exists", f"{target} already exists")
        if not new_dir.parent.is_dir() and old_dir.is_dir():
            new_dir.parent.mkdir(parents=True)
        members = {r.uuid for r, _p in inside}
        others = [r for r in domains if r.uuid not in members]
        old_resolved, new_resolved = resolve(old_dir), resolve(new_dir)
        there = old_dir.is_dir()
        if there and (blockers := _dependents(backend, [old_resolved], others, config)):
            raise ApiException(
                409, "library.backing_in_use", "Linked clones depend on: " + ", ".join(blockers)
            )
        moves = []
        folders = {}
        for record, place in inside:
            folders[record.uuid] = target + place.folder[len(folder) :]
            on_disk = place.vm_dir is not None and place.vm_dir.is_relative_to(old_resolved)
            if there and place.managed and on_disk:
                moves.append(_Move(record, old_resolved, new_resolved))
        before = {record.uuid: place.folder for record, place in inside}
        if not there:
            _apply_moves(backend, config, moves, folders)
        else:
            _carry(backend, config, old_resolved, new_resolved, moves, folders, before)
    return target


def _carry(
    backend: Backend,
    config: Config,
    old: Path,
    new: Path,
    moves: list[_Move],
    folders: dict[str, str],
    before: dict[str, str],
) -> None:
    """Rename a folder and tell its VMs; all of it is undone when a step fails."""
    try:
        os.rename(old, new)
    except OSError as exc:
        raise ApiException(500, "library.move_failed", str(exc)) from exc
    try:
        _rebase_internal_chains(backend, moves)
        _apply_moves(backend, config, moves, folders)
    except Exception:
        os.rename(new, old)
        for move in moves:
            back = _Move(move.record, move.new_dir, move.old_dir)
            with contextlib.suppress(BackendError, OSError):
                _rebase_internal_chains(backend, [back])
            with contextlib.suppress(BackendError, OSError):
                _apply_moves(backend, config, [back], {})
        for uuid, folder in before.items():
            with contextlib.suppress(BackendError, OSError):
                set_folder(backend, uuid, folder, config)
        raise


@dataclass(slots=True)
class FolderDeletionPlan:
    folder: str
    vms: list[VmDeletion] = field(default_factory=list)
    extra_files: list[str] = field(default_factory=list)
    keep: list[KeptFile] = field(default_factory=list)
    running: list[str] = field(default_factory=list)


def plan_folder_deletion(backend: Backend, config: Config, folder: str) -> FolderDeletionPlan:
    folder = check_folder(folder)
    if not folder:
        raise ApiException(422, "library.invalid_name", "the top level cannot be deleted")
    root = _require_root(config)
    domains = _snapshot(backend)
    plan = FolderDeletionPlan(folder)
    places = placements(domains, config)
    members = {
        r.uuid for r, p in zip(domains, places, strict=True) if _in_subtree(p.folder, folder)
    }
    others = [r for r in domains if r.uuid not in members]
    planned: set[str] = set()
    for record in domains:
        if record.uuid not in members:
            continue
        if record.active:
            plan.running.append(record.name)
        vm_plan = plan_files(backend, record, others, config)
        plan.vms.append(
            VmDeletion(record.uuid, record.name, vm_plan.delete, vm_plan.keep, vm_plan.delete_nvram)
        )
        planned.update(vm_plan.delete)
        planned.update(k.path for k in vm_plan.keep)

    folder_dir = _folder_dir(root, folder)
    if folder_dir.is_dir():
        used = used_elsewhere(backend, others, config, planned)
        for path in sorted(resolve(folder_dir).rglob("*")):
            if not path.is_file() or str(path) in planned:
                continue
            p = str(path)
            if path.is_symlink() or not in_library(p, config):
                plan.keep.append(KeptFile(p, "outside_library"))
            elif in_iso_library(p, config) or path.suffix.lower() == ".iso":
                plan.keep.append(KeptFile(p, "iso"))
            elif p in used:
                plan.keep.append(KeptFile(p, "shared"))
            else:
                plan.extra_files.append(p)
    return plan


def vms_in(backend: Backend, config: Config, folder: str) -> set[str]:
    """The UUIDs of the VMs of a folder and of those inside it."""
    folder, domains = check_folder(folder), _snapshot(backend)
    places = placements(domains, config)
    return {r.uuid for r, p in zip(domains, places, strict=True) if _in_subtree(p.folder, folder)}


def delete_folder(backend: Backend, config: Config, folder: str) -> list[str]:
    """Delete every VM and file of the folder; return the paths that could not go."""
    root = _require_root(config)
    with _lock:
        plan = plan_folder_deletion(backend, config, folder)
        if plan.running:
            raise ApiException(
                409, "library.vms_running", "Power off first: " + ", ".join(plan.running)
            )
        undefine_vms(backend, plan.vms)
        failed = remove_files([p for vm in plan.vms for p in vm.delete] + plan.extra_files, config)
        remove_empty_dirs(_folder_dir(root, plan.folder))
        return failed


def undefine_vms(backend: Backend, vms: Iterable[VmDeletion]) -> None:
    for vm in vms:
        backend.vms.undefine(vm.uuid, delete_nvram=vm.delete_nvram)


def remove_files(paths: Iterable[str], config: Config) -> list[str]:
    """Delete planned files, each checked again inside the library; return failures."""
    failed: list[str] = []
    for path in paths:
        if not in_library(path, config):
            failed.append(path)
            continue
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        except OSError:
            failed.append(path)
    return failed


def remove_empty_dirs(top: Path) -> None:
    if top.is_dir():
        for current, _dirs, _files in os.walk(resolve(top), topdown=False):
            with contextlib.suppress(OSError):
                Path(current).rmdir()  # only succeeds on empty folders


# Moving a VM


def _find(domains: list[VmFiles], uuid: str) -> VmFiles:
    found = next((r for r in domains if r.uuid == uuid), None)
    if found is None:
        raise ApiException(404, "libvirt.no_domain", "Domain not found")
    return found


def move_vm(backend: Backend, config: Config, uuid: str, folder: str) -> str:
    folder = check_folder(folder)
    with _lock:
        domains = _snapshot(backend)
        record = _find(domains, uuid)
        place = placement(record, config, (r for r in domains if r.uuid != uuid))
        if place.folder == folder:
            return folder
        if folder:
            root = _require_root(config)
            target_parent = _folder_dir(root, folder)
            if not target_parent.is_dir():
                raise ApiException(404, "library.gone", f"{folder} does not exist")

        if not place.managed or place.vm_dir is None:
            # Not our files: only the note kept with the VM changes.
            set_folder(backend, uuid, folder, config)
            return folder

        if record.active:
            raise ApiException(409, "vm.not_shut_off", "Power the virtual machine off first")
        _no_snapshots(backend, [record])
        if "missing_files" in place.drift:
            raise ApiException(
                409, "library.drift", "Files were moved by hand; fix the gap before moving"
            )
        root = _require_root(config)
        old_dir = place.vm_dir
        new_dir = resolve(_folder_dir(root, folder)) / old_dir.name
        if new_dir.exists():
            raise ApiException(409, "library.exists", f"{new_dir} already exists")
        others = [r for r in domains if r.uuid != uuid]
        if blockers := _dependents(backend, [old_dir], others, config):
            raise ApiException(
                409, "library.backing_in_use", "Linked clones depend on: " + ", ".join(blockers)
            )
        move = _Move(record, old_dir, new_dir)
        before = {uuid: place.folder}
        _carry(backend, config, old_dir, new_dir, [move], {uuid: folder}, before)
    return folder


# Loose files in the library put in the VM's own folder


@dataclass(slots=True)
class TidyPlan:
    vm_dir: str
    moves: list[tuple[str, str]]


def _tidy_plan(config: Config, record: VmFiles, name: str, place: Placement) -> TidyPlan:
    if place.files != "loose":
        raise ApiException(
            409, "library.nothing_to_tidy", "The files are already in their own folder"
        )
    if not is_file_name(name):
        raise ApiException(422, "library.invalid_name", f"invalid folder name: {name}")
    root = _require_root(config)
    vm_dir = resolve(_folder_dir(root, place.folder)) / name
    if vm_dir.exists():
        raise ApiException(409, "library.exists", f"{vm_dir} already exists")
    moves: list[tuple[str, str]] = []
    for path in _file_disks(record):
        target = vm_dir / Path(path).name
        n = 2
        while str(target) in (t for _s, t in moves):
            target = vm_dir / f"{Path(path).stem}-{n}{Path(path).suffix}"
            n += 1
        moves.append((path, str(target)))
    return TidyPlan(str(vm_dir), moves)


def plan_tidy(backend: Backend, config: Config, uuid: str) -> TidyPlan:
    domains = _snapshot(backend)
    record = _find(domains, uuid)
    place = placement(record, config, (r for r in domains if r.uuid != uuid))
    return _tidy_plan(config, record, record.name, place)


def tidy_vm_files(backend: Backend, config: Config, uuid: str) -> TidyPlan:
    """Move the loose disk files of a VM into <folder>/<VM name>/, inside the library."""
    with _lock:
        domains = _snapshot(backend)
        record = _find(domains, uuid)
        others = [r for r in domains if r.uuid != uuid]
        place = placement(record, config, others)
        plan = _tidy_plan(config, record, record.name, place)
        if record.active:
            raise ApiException(409, "vm.not_shut_off", "Power the virtual machine off first")
        _no_snapshots(backend, [record])
        if "missing_files" in place.drift:
            raise ApiException(
                409, "library.drift", "Files were moved by hand; fix the gap before moving"
            )
        used = {resolve(p) for other in others for p in _file_disks(other)}
        sources = [resolve(src) for src, _t in plan.moves]
        if blockers := [str(p) for p in sources if p in used] + _dependents(
            backend, [], others, config, sources
        ):
            raise ApiException(
                409, "library.backing_in_use", "Other VMs use these files: " + ", ".join(blockers)
            )
        Path(plan.vm_dir).mkdir(parents=True)
        done: list[tuple[str, str]] = []
        try:
            for src, target in plan.moves:
                os.rename(src, target)
                done.append((src, target))
            backend.vms.repoint_disks(uuid, dict(plan.moves))
            set_folder(backend, uuid, place.folder, config)
        except Exception as exc:
            for src, target in reversed(done):
                os.rename(target, src)  # put things back as they were
            with contextlib.suppress(OSError):
                Path(plan.vm_dir).rmdir()
            if isinstance(exc, OSError):
                raise ApiException(500, "library.move_failed", str(exc)) from exc
            raise
    return plan


# Bringing an outside VM into the library


@dataclass(slots=True)
class ImportResult:
    copied: list[str] = field(default_factory=list)
    originals: list[str] = field(default_factory=list)


def import_vm_files(backend: Backend, config: Config, uuid: str, folder: str) -> ImportResult:
    """Copy an outside VM's disks into the library and point the VM at the copies.

    The originals are left in place (KVM Studio never deletes outside its root);
    the result lists them so the user can remove them.
    """
    folder = check_folder(folder)
    root = _require_root(config)
    with _lock:
        domains = _snapshot(backend)
        record = _find(domains, uuid)
        name = record.name
        if record.active:
            raise ApiException(409, "vm.not_shut_off", "Power the virtual machine off first")
        sources = [p for p in _file_disks(record) if not in_library(p, config)]
        if not sources:
            raise ApiException(
                409, "library.already_inside", "The disks are already in the library"
            )
        if not is_file_name(name):
            raise ApiException(422, "library.invalid_name", f"invalid folder name: {name}")
        vm_dir = resolve(_folder_dir(root, folder)) / name
        if vm_dir.exists():
            raise ApiException(409, "library.exists", f"{vm_dir} already exists")
        for src in sources:
            if not os.access(src, os.R_OK):
                raise ApiException(403, "library.unreadable", f"{src} is not readable")

        vm_dir.mkdir(parents=True)
        result = ImportResult()
        mapping: dict[str, str] = {}
        try:
            declared = {d.path: d.format for d in record.disks if d.path}
            for i, src in enumerate(sources):
                src_fmt = declared.get(src, "raw")
                fmt = "qcow2" if src_fmt == "qcow2" else "raw"
                suffix = "" if i == 0 else f"-{i + 1}"
                dest = vm_dir / f"{name}{suffix}.{fmt}"
                backend.storage.convert(Path(src), src_fmt, dest, fmt)
                mapping[src] = str(dest)
                result.copied.append(str(dest))
                result.originals.append(src)
        except (BackendError, OSError) as exc:
            shutil.rmtree(vm_dir, ignore_errors=True)
            raise ApiException(500, "library.copy_failed", str(exc)) from exc

        try:
            backend.vms.adopt_copies(uuid, mapping)
        except BackendError:
            shutil.rmtree(vm_dir, ignore_errors=True)  # the VM still has its own disks
            raise
        set_folder(backend, uuid, folder, config)
    return result


def placement_of(backend: Backend, config: Config, uuid: str) -> Placement:
    domains = _snapshot(backend)
    record = _find(domains, uuid)
    return placement(record, config, (r for r in domains if r.uuid != uuid))
