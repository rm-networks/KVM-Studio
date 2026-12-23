"""Operations cut in the middle leave nothing behind."""

from __future__ import annotations

import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from kvmstudio.backend import Backend
from kvmstudio.backend.linux.connection import LibvirtConnection
from kvmstudio.backend.select import as_backend
from kvmstudio.backend.types import DiskRef
from kvmstudio.services import unfinished
from kvmstudio.services.tasks import Task
from kvmstudio.services.unfinished import Sent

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
