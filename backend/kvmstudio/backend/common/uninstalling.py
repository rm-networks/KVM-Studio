"""Uninstalling KVM Studio: what may go, then only that.

Same rules as deleting a VM: a file is deleted only inside the library root
(<location>/KVM-Studio/VM), never an ISO, never a file another VM still
needs. Only VMs whose files are in the library are deleted; VMs created
elsewhere are always kept, and so are the networks they use.
"""

from __future__ import annotations

import contextlib
import shutil
from collections.abc import Callable
from pathlib import Path

from ...config import Config, config_dir
from ...errors import ApiException
from ...paths import LIBRARY_DIRNAME, in_iso_library, in_library, library_root, resolve
from ...services import library
from ...services.deletion import plan_files, used_elsewhere
from ..errors import BackendError, Denied, Unavailable
from ..protocol import Backend
from ..types import (
    KeptFile,
    NetworkRemoval,
    UninstallChoices,
    UninstallPlan,
    UninstallReport,
    VmDeletion,
)


def _settings_files(directory: Path) -> list[str]:
    if not directory.is_dir() or directory.is_symlink():
        return []
    return sorted(str(p) for p in directory.rglob("*") if p.is_file() or p.is_symlink())


def plan(
    backend: Backend,
    config: Config,
    settings_dir: Path | None = None,
    iso_rights: tuple[list[str], int] = ([], 0),
) -> UninstallPlan:
    """What would go. iso_rights: the ISO libraries whose rights were changed, and how many."""
    result = UninstallPlan(str(root) if (root := library_root(config)) else None)
    result.iso_libraries, result.iso_acl_entries = iso_rights
    result.settings = _settings_files(settings_dir or config_dir())
    try:
        _virtual_machines(backend, config, root, result)
    except (Unavailable, Denied):
        # Without the hypervisor, KVM Studio can still be removed, with nothing else.
        return UninstallPlan(
            result.library_root,
            iso_libraries=result.iso_libraries,
            iso_acl_entries=result.iso_acl_entries,
            settings=result.settings,
            unreachable=True,
        )
    return result


def _virtual_machines(
    backend: Backend, config: Config, root: Path | None, result: UninstallPlan
) -> None:
    domains = backend.vms.files()
    places = library.placements(domains, config)
    managed = {r.uuid for r, p in zip(domains, places, strict=True) if p.managed}
    others = [r for r in domains if r.uuid not in managed]
    planned: set[str] = set()
    for record in domains:
        if record.uuid not in managed:
            result.kept_vms.append(record.name)
            continue
        if record.active:
            result.running.append(record.name)
        files = plan_files(backend, record, others, config)
        result.vms.append(
            VmDeletion(record.uuid, record.name, files.delete, files.keep, files.delete_nvram)
        )
        planned.update(files.delete)
        planned.update(k.path for k in files.keep)

    if root is not None and root.is_dir():
        used = used_elsewhere(backend, others, config, planned)
        for path in sorted(resolve(root).rglob("*")):
            p = str(path)
            if not path.is_file() or p in planned:
                continue
            if path.is_symlink() or not in_library(p, config):
                result.keep.append(KeptFile(p, "outside_library"))
            elif in_iso_library(p, config) or path.suffix.lower() == ".iso":
                result.keep.append(KeptFile(p, "iso"))
            elif p in used:
                result.keep.append(KeptFile(p, "shared"))
            else:
                result.extra_files.append(p)

    deleted_names = {vm.name for vm in result.vms}
    for info in backend.networks.all():
        if not info.managed or info.bridge is None:
            continue
        users = sorted(info.used_by)
        result.networks.append(
            NetworkRemoval(
                info.name,
                info.bridge,
                [u for u in users if u not in deleted_names],
                [u for u in users if u in deleted_names],
            )
        )


def execute(
    backend: Backend,
    config: Config,
    choices: UninstallChoices,
    current: UninstallPlan,
    plan_id: str,
    settings_dir: Path | None = None,
    clear_iso_rights: Callable[[bool], list[str]] | None = None,
) -> UninstallReport:
    """Delete what the plan said; current is the plan made again just now."""
    settings_dir = settings_dir or config_dir()
    if current.plan_id != plan_id:
        raise ApiException(409, "uninstall.plan_changed", "Something changed: review the plan")
    report = UninstallReport()
    with contextlib.suppress(BackendError, OSError):
        backend.platform.work_when_closed(False)

    if choices.delete_vms and current.vms:
        if current.running:
            raise ApiException(
                409, "library.vms_running", "Power off first: " + ", ".join(current.running)
            )
        library.undefine_vms(backend, current.vms)
        report.deleted_vms = [vm.name for vm in current.vms]
        files = [p for vm in current.vms for p in vm.delete] + current.extra_files
        report.failed_files = library.remove_files(files, config)
        root = library_root(config)
        if root is not None:
            library.remove_empty_dirs(root)
            parent = root.parent
            if parent.name == LIBRARY_DIRNAME and parent.is_dir():
                library.remove_empty_dirs(parent)

    if choices.delete_networks:
        for removal in current.networks:
            users = removal.used_by_kept + ([] if choices.delete_vms else removal.used_by_deleted)
            if users:
                report.kept_networks.append(removal.name)
                continue
            try:
                backend.networks.delete(removal.name)
                report.deleted_networks.append(removal.name)
            except BackendError:
                report.kept_networks.append(removal.name)

    if clear_iso_rights is not None and (current.iso_libraries or current.iso_acl_entries):
        try:
            report.removed_acls = clear_iso_rights(choices.remove_iso_acls)
        except BackendError:
            report.iso_failed = True

    # Only the KVM Studio settings folder itself, never a link to elsewhere.
    if choices.delete_settings and current.settings and settings_dir.name == "kvm-studio":
        shutil.rmtree(settings_dir, ignore_errors=True)
        report.deleted_settings = not settings_dir.exists()
    return report
