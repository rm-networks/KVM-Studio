"""The UEFI variables and the TPM: kept with the VM, its snapshots and its backups."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from uuid import uuid4

import pytest

from kvmstudio.backend.errors import Conflict
from kvmstudio.backend.types import OptionsChange
from kvmstudio.backend.windows import WindowsBackend
from kvmstudio.backend.windows.store import Disk, Machine

from .lab import open_backend

pytestmark = pytest.mark.skipif(shutil.which("qemu-system-x86_64") is None, reason="needs QEMU")


@pytest.fixture
def backend(tmp_path: Path) -> WindowsBackend:
    return open_backend(tmp_path / "app")


def add(backend: WindowsBackend, folder: Path, *, secure: bool = True) -> Machine:
    from kvmstudio.backend.common import qemu_img

    folder.mkdir(exist_ok=True)
    qemu_img.create(folder / "pc.qcow2", "qcow2", 1, preallocate=False)
    machine = Machine(
        str(uuid4()), "pc", 128, 1, "q35",
        nvram=str(folder / "pc_VARS.json") if secure else None, secure_boot=secure,
        tpm=str(folder / "pc_TPM.bin") if secure else None,
        disks=[Disk("sda", "sata", str(folder / "pc.qcow2"), "qcow2")],
    )  # fmt: skip
    backend.store.add(machine)
    if secure:
        (folder / "pc_VARS.json").write_text('{"version": 2, "variables": []}')
        (folder / "pc_TPM.bin").write_bytes(b"first")
    return machine


def test_a_snapshot_keeps_the_tpm(backend: WindowsBackend, tmp_path: Path) -> None:
    vm = add(backend, tmp_path / "pc")
    state = tmp_path / "pc" / "pc_TPM.bin"
    backend.snapshots.take(vm.uuid, "before", "")
    state.write_bytes(b"second")
    backend.snapshots.revert(vm.uuid, "before")
    assert state.read_bytes() == b"first"
    backend.snapshots.delete(vm.uuid, "before")
    assert sorted(p.name for p in state.parent.iterdir()) == [
        "pc.qcow2", "pc_TPM.bin", "pc_VARS.json",
    ]  # fmt: skip


def test_deleting_the_vm_leaves_no_state(backend: WindowsBackend, tmp_path: Path) -> None:
    vm = add(backend, tmp_path / "pc")
    backend.snapshots.take(vm.uuid, "before", "")
    backend.vms.undefine(vm.uuid, delete_nvram=True)
    assert [p.name for p in (tmp_path / "pc").iterdir()] == ["pc.qcow2"]


def test_the_tpm_goes_to_a_backup_and_back(backend: WindowsBackend, tmp_path: Path) -> None:
    vm = add(backend, tmp_path / "pc")
    state, kept = tmp_path / "pc" / "pc_TPM.bin", tmp_path / "tpm"
    assert backend.vms.tpm_state(vm.uuid, kept) is True
    # The header swtpm writes: version, oldest reader, its size, flags, total size.
    assert kept.read_bytes() == b"\x02\x01\x00\x0a\x00\x00\x00\x00\x00\x0f" + b"first"
    state.unlink()
    assert backend.vms.set_tpm_state(vm.uuid, kept) is True
    assert state.read_bytes() == b"first"


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"first",
        b"\x02\x01\x00\x0a\x00\x01\x00\x00\x00\x0ffirst",  # encrypted
        b"\x02\x01\x00\x0a\x00\x00\x00\x00\x00\xfffirst",  # cut
        b"\x02\x01\xff\xff\x00\x00\x00\x00\x00\x0ffirst",
        b"\x09\x09\x00\x0a\x00\x00\x00\x00\x00\x0ffirst",  # from a later version
    ],
)
def test_what_is_no_tpm_is_refused(backend: WindowsBackend, tmp_path: Path, content: bytes) -> None:
    vm = add(backend, tmp_path / "pc")
    (tmp_path / "tpm").write_bytes(content)
    assert backend.vms.set_tpm_state(vm.uuid, tmp_path / "tpm") is False
    assert (tmp_path / "pc" / "pc_TPM.bin").read_bytes() == b"first"


def test_variables_of_another_firmware_are_refused(backend: WindowsBackend, tmp_path: Path) -> None:
    vm = add(backend, tmp_path / "pc")
    dump = tmp_path / "vars"
    for content in (b"\xff" * 0x84000, b"[]", b'{"variables": 3}'):
        dump.write_bytes(content)
        assert backend.vms.set_firmware_variables(vm.uuid, dump) is False
    assert backend.vms.firmware_variables(vm.uuid, dump) is True
    assert json.loads(dump.read_bytes())["version"] == 2


def test_the_options_turn_them_on(backend: WindowsBackend, tmp_path: Path) -> None:
    vm = add(backend, tmp_path / "pc", secure=False)
    backend.options.update(vm.uuid, OptionsChange(secure_boot=True))
    assert backend.options.get(vm.uuid).secure_boot is False  # not without UEFI
    backend.options.update(vm.uuid, OptionsChange(firmware="uefi", secure_boot=True, tpm=True))
    now = backend.options.get(vm.uuid)
    assert (now.firmware, now.secure_boot, now.tpm) == ("uefi", True, True)
    assert backend.store.get(vm.uuid).tpm == str(tmp_path / "pc" / "pc_TPM.bin")
    backend.options.update(vm.uuid, OptionsChange(secure_boot=False))
    assert backend.store.get(vm.uuid).nvram == str(tmp_path / "pc" / "pc_VARS.fd")
    # The keys of a disk may be in there: asked first once a system is installed.
    (tmp_path / "pc" / "pc.qcow2").write_bytes(b"0" * (300 * 1024 * 1024))
    with pytest.raises(Conflict, match="may stop"):
        backend.options.update(vm.uuid, OptionsChange(tpm=False))
