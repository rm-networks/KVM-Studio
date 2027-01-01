"""Operations cut in the middle leave nothing behind."""

from __future__ import annotations

import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from kvmstudio.backend import Backend
from kvmstudio.backend.linux.connection import LibvirtConnection
from kvmstudio.backend.select import as_backend
from kvmstudio.backend.types import DiskRef, VmFiles
from kvmstudio.services import unfinished
from kvmstudio.services.tasks import Task
from kvmstudio.services.unfinished import Asked, Sent

VOLUME = "local:import/kvmstudio-0123456789ab-0.qcow2"


@pytest.fixture
def backend(conn: LibvirtConnection) -> Backend:
    return as_backend(conn)


def cut(folder: Path, *sent: str) -> None:
    """Another KVM Studio, killed in the middle of a copy."""
    script = f"""
import os
from pathlib import Path
from kvmstudio.services.unfinished import Leftovers, Sent
left = Leftovers("cut")
left.add_folder(Path({str(folder)!r}))
for volume in {list(sent)!r}:
    left.add_sent(Sent("pve", 8006, "node", volume))
os._exit(9)
"""
    path = str(Path(unfinished.__file__).parents[2])
    script = f"import sys; sys.path.insert(0, {path!r})\n{script}"
    done = subprocess.run([sys.executable, "-c", script])  # noqa: S603
    assert done.returncode == 9


def test_what_a_killed_copy_made_is_removed(backend: Backend, tmp_path: Path) -> None:
    folder, other = tmp_path / "VM", tmp_path / "other"
    for made in (folder, other):
        made.mkdir()
        (made / "disk.qcow2").write_bytes(b"half")
    cut(folder)
    assert unfinished.clean_here(backend) == [folder]
    assert not folder.exists()
    assert other.exists()
    assert list(unfinished.folder().iterdir()) == []


def test_a_running_copy_is_left_alone(backend: Backend, tmp_path: Path) -> None:
    folder = tmp_path / "VM"
    folder.mkdir()
    task = Task(id="t", kind="clone")
    task.leftovers.add_folder(folder)
    assert unfinished.clean_here(backend) == []
    assert folder.exists()
    task.leftovers.close()
    assert list(unfinished.folder().iterdir()) == []


def test_the_folder_of_a_vm_is_never_removed(backend: Backend, tmp_path: Path) -> None:
    used = tmp_path / "used"
    used.mkdir()
    cut(used)
    disk = DiskRef("disk", "file", str(used / "a.qcow2"), "sda", False, ())
    record = replace(backend.vms.files()[0], disks=(disk,))
    holding = SimpleNamespace(vms=SimpleNamespace(files=lambda: [record]))
    assert unfinished.clean_here(cast(Backend, holding)) == []
    assert used.exists()


def _half_made(folder: Path, *, name: str = "", active: bool = False) -> tuple[Any, list[str]]:
    """A backend with one VM in this folder, and what is asked of it."""
    disk = DiskRef("disk", "file", str(folder / "a.qcow2"), "sda", False, ())
    vm = VmFiles("u", name or folder.name, active, (disk,), None, {})
    asked: list[str] = []
    vms = SimpleNamespace(
        files=lambda: [vm],
        undefine=lambda uuid, delete_nvram: asked.append(f"undefine {uuid} {delete_nvram}"),
        stop_copies=lambda path: asked.append(f"stop {path.name}"),
    )
    return SimpleNamespace(vms=vms), asked


def _cut_while_bringing_disks(folder: Path) -> None:
    task = Task(id="moved", kind="pve_download")
    task.leftovers.can_go_on(Asked("pve_download", "/api/x", {"live": True}, "Web", 1.0))
    task.leftovers.from_the_start()
    task.leftovers.half_made(True)
    task.leftovers.add_folder(folder)
    task.leftovers.leave()


def test_a_vm_half_made_goes_and_its_copy_can_be_asked_again(tmp_path: Path) -> None:
    folder = tmp_path / "Web"
    folder.mkdir()
    _cut_while_bringing_disks(folder)
    backend, asked = _half_made(folder)
    assert unfinished.clean_here(backend) == [folder]
    assert asked == ["undefine u True", "stop Web"]
    assert not folder.exists()
    # Nothing is left to remove, and what was asked is still offered.
    assert unfinished.clean_here(backend) == []
    (left,) = unfinished.can_go_on()
    assert (left.folders, left.done.get("again")) == ([], True)


@pytest.mark.parametrize("since", [{"name": "Mine"}, {"active": True}])
def test_a_vm_taken_over_by_the_person_is_kept(tmp_path: Path, since: dict[str, Any]) -> None:
    folder = tmp_path / "Web"
    folder.mkdir()
    _cut_while_bringing_disks(folder)
    backend, asked = _half_made(folder, **since)
    assert unfinished.clean_here(backend) == []
    assert asked == []
    assert folder.exists()


@pytest.mark.parametrize(
    ("volume", "ours"),
    [
        ("vm:01234567-89ab-cdef-0123-456789abcdef", True),
        ("vm:100", False),
        ("dir:[store] kvmstudio-0123456789ab", True),
        ("dir:[store] Web", False),
        ("snapshot:12:kvmstudio-move-0a1b2c", True),
        ("snapshot:12:before update", False),
        ("service:TSM-SSH", True),
        ("service:vpxa", False),
    ],
)
def test_only_what_a_copy_made_is_undone_there(tmp_path: Path, volume: str, ours: bool) -> None:
    cut(tmp_path / "never", volume)
    unfinished.clean_here(_half_made(tmp_path)[0])
    deleted: list[str] = []
    unfinished.clean_there("pve", 8006, lambda _n, v: deleted.append(v))
    assert deleted == ([volume] if ours else [])


def test_files_on_a_server_wait_for_it(backend: Backend, tmp_path: Path) -> None:
    cut(tmp_path / "never", VOLUME, "local:iso/debian.iso")
    unfinished.clean_here(backend)
    deleted: list[tuple[str, str]] = []

    def away(_node: str, _volume: str) -> None:
        raise OSError("no route")

    assert unfinished.clean_there("other", 8006, away) == []
    assert unfinished.clean_there("pve", 8006, away) == []
    # Only names KVM Studio gives are deleted, whatever the file says.
    assert unfinished.clean_there("pve", 8006, lambda n, v: deleted.append((n, v))) == [VOLUME]
    assert deleted == [("node", VOLUME)]
    assert list(unfinished.folder().iterdir()) == []


def test_what_a_lost_server_kept_is_remembered(tmp_path: Path) -> None:
    task = Task(id="t", kind="pve_upload")
    task.leftovers.add_folder(tmp_path)
    task.leftovers.add_sent(Sent("pve", 8006, "node", VOLUME))
    task.leftovers.close()
    assert unfinished.clean_there("pve", 8006, lambda _n, _v: None) == [VOLUME]
