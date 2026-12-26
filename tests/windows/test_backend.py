"""The Windows backend as the application uses it, with real QEMU processes."""

from __future__ import annotations

import shutil
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from kvmstudio.backend.common import live_space
from kvmstudio.backend.errors import Conflict, NotFound, Unsupported
from kvmstudio.backend.types import NewVm, NicChoice, OptionsChange, ScanChoice
from kvmstudio.backend.windows import WindowsBackend, live_copy, wire
from kvmstudio.backend.windows.command import device_id
from kvmstudio.backend.windows.runtime import Runtime
from kvmstudio.backend.windows.system import Adapter
from kvmstudio.config import Config
from kvmstudio.services.tasks import Cancelled, Task

from .lab import FakeSystem, open_backend, programs

pytestmark = pytest.mark.skipif(
    shutil.which("qemu-system-x86_64") is None,
    reason="needs QEMU",
)


@pytest.fixture
def config(tmp_path: Path) -> Config:
    location = tmp_path / "vms"
    (location / "KVM-Studio" / "VM").mkdir(parents=True)
    return Config.model_validate({"storage": {"vm_default_location": str(location)}})


@pytest.fixture
def system() -> FakeSystem:
    return FakeSystem()


@pytest.fixture
def backend(tmp_path: Path, system: FakeSystem) -> Iterator[WindowsBackend]:
    # A short folder: the path of a local socket holds 107 bytes.
    backend = open_backend(tmp_path / "s", system)
    backend.networks.restore_defaults()
    yield backend
    for uuid, _name in backend.vms.running():
        backend.vms.power(uuid, "poweroff")
    for network in backend.networks.all():
        backend.networks.set_state(network.name, active=False, autostart=False)
    backend.close()


def new_vm(name: str, **changes: object) -> NewVm:
    values = {
        "name": name, "folder": "", "profile": "linux", "iso": None, "existing_disk": None,
        "disk_gib": 1, "nics": [NicChoice("kvmnet8", "virtio")], "disk_bus": "virtio",
        "disk_format": "qcow2", "preallocate": False, "memory_mib": 256, "vcpus": 1, "uefi": True,
    }  # fmt: skip
    return NewVm(**(values | changes))  # type: ignore[arg-type]


def qemu_img(*arguments: str) -> None:
    subprocess.run([str(programs().qemu_img), *arguments], check=True)  # noqa: S603


def write_mark(disk: Path, mark: bytes) -> None:
    raw = disk.with_name("mark.raw")
    with raw.open("wb") as out:
        out.write(mark * 65536)
        out.truncate(1024**3)
    qemu_img("convert", "-n", "-f", "raw", "-O", "qcow2", str(raw), str(disk))
    raw.unlink()


def read_mark(disk: Path) -> bytes:
    raw = disk.with_name("mark.raw")
    qemu_img("dd", "-O", "raw", "bs=64k", "count=1", f"if={disk}", f"of={raw}")
    mark = raw.read_bytes()[:1]
    raw.unlink()
    return mark


def test_a_snapshot_gives_back_the_disks_and_the_hardware(
    backend: WindowsBackend, config: Config
) -> None:
    uuid = backend.creation.create(config, new_vm("snap"))
    disk = Path(str(backend.store.get(uuid).drives("disk")[0].path))
    write_mark(disk, b"1")
    backend.snapshots.check_new(uuid, "before", "", False)
    backend.snapshots.take(uuid, "before", "clean")
    write_mark(disk, b"2")
    assert read_mark(disk) == b"2"
    backend.hardware.set_cpu_memory(uuid, 512, 1)
    backend.vms.rename(uuid, "renamed")
    backend.snapshots.revert(uuid, "before")
    machine = backend.store.get(uuid)
    assert read_mark(Path(str(machine.drives("disk")[0].path))) == b"1"
    assert (machine.memory_mib, machine.name) == (256, "renamed")
    assert [(s.name, s.current) for s in backend.snapshots.all(uuid)] == [("before", True)]
    backend.snapshots.delete(uuid, "before")
    assert backend.snapshots.all(uuid) == []


def test_the_files_of_a_vm_go_as_soon_as_it_is_off(backend: WindowsBackend, config: Config) -> None:
    for turn in range(3):
        uuid = backend.creation.create(config, new_vm(f"vm {turn}"))
        backend.vms.power(uuid, "start")
        backend.vms.power(uuid, "poweroff")
        machine = backend.store.get(uuid)
        Path(str(machine.drives("disk")[0].path)).unlink()
        Path(str(machine.nvram)).unlink()


def _has_our_tpm() -> bool:
    """The QEMU of the Windows installer alone has one inside itself."""
    qemu = shutil.which("qemu-system-x86_64")
    if qemu is None or not programs().secure_firmware.is_file():
        return False
    known = subprocess.run(  # noqa: S603
        [qemu, "-tpmdev", "help"], capture_output=True, text=True, check=False
    )
    return "libtpms" in known.stdout + known.stderr


@pytest.mark.skipif(not _has_our_tpm(), reason="needs the QEMU of the Windows installer")
def test_secure_boot_and_the_tpm_last(backend: WindowsBackend, config: Config) -> None:
    uuid = backend.creation.create(config, new_vm("safe", secure_boot=True, tpm=True))
    machine = backend.store.get(uuid)
    variables, tpm = Path(str(machine.nvram)), Path(str(machine.tpm))
    empty = programs().secure_variables.read_bytes()
    backend.vms.power(uuid, "start")
    found = backend._runtime.execute(uuid, "query-tpm")
    assert [t["model"] for t in found] == ["tpm-crb"]
    # The firmware writes to both as it starts.
    deadline = time.monotonic() + 100
    while (variables.read_bytes() == empty or not (tpm.exists() and tpm.stat().st_size)) and (
        time.monotonic() < deadline
    ):
        time.sleep(0.5)
    backend.vms.power(uuid, "poweroff")
    assert variables.read_bytes() != empty
    kept = tpm.read_bytes()
    assert kept
    backend.vms.power(uuid, "start")
    assert backend.vms.record(uuid).active
    backend.vms.power(uuid, "poweroff")
    assert len(tpm.read_bytes()) == len(kept)


def test_the_current_folder_does_not_matter(
    backend: WindowsBackend, config: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """System32 has a folder of this name, which QEMU took for its keymap."""
    (tmp_path / "here" / "en-us").mkdir(parents=True)
    monkeypatch.chdir(tmp_path / "here")
    uuid = backend.creation.create(config, new_vm("anywhere"))
    backend.vms.power(uuid, "start")
    assert backend.vms.record(uuid).active


def test_the_log_goes_with_its_vm(backend: WindowsBackend, config: Config, tmp_path: Path) -> None:
    uuid = backend.creation.create(config, new_vm("logged"))
    backend.vms.power(uuid, "start")
    assert list(tmp_path.rglob(f"{uuid}.log"))
    backend.vms.power(uuid, "poweroff")
    backend.vms.undefine(uuid, delete_nvram=True)
    assert not list(tmp_path.rglob(f"{uuid}.log"))


def test_a_running_vm_takes_no_snapshot(backend: WindowsBackend, config: Config) -> None:
    uuid = backend.creation.create(config, new_vm("busy"))
    backend.vms.power(uuid, "start")
    with pytest.raises(Unsupported) as err:
        backend.snapshots.check_new(uuid, "now", "", True)
    assert err.value.code == "snapshot.power_off_first"


def test_a_copy_cut_by_the_end_of_kvm_studio_does_not_stop_the_next_one(
    backend: WindowsBackend, config: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(live_space, "KEEP_FREE", 0)
    uuid = backend.creation.create(config, new_vm("cut"))
    backend.vms.power(uuid, "start")
    with monkeypatch.context() as killed:  # QEMU is told nothing, as after a kill
        killed.setattr(live_copy, "_let_go", lambda *_: None)
        killed.setattr(live_copy, "_follow", lambda *_: (_ for _ in ()).throw(Cancelled()))
        with pytest.raises(Cancelled):
            backend.creation.prepare_export(uuid, tmp_path / "a.ova", live=True)(
                Task("t", "backup")
            )
    held = backend._runtime.execute(uuid, "query-named-block-nodes")
    assert any(n["node-name"] == "copy-0" for n in held)
    backend._runtime.close()
    backend._runtime.find_running()
    held = backend._runtime.execute(uuid, "query-named-block-nodes")
    assert not any(n["node-name"] == "copy-0" for n in held)
    backend.creation.prepare_export(uuid, tmp_path / "b.ova", live=True)(Task("t", "backup"))
    assert backend.vms.record(uuid).active


def test_a_running_vm_is_copied_as_it_was_at_one_instant(
    backend: WindowsBackend, config: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(live_space, "KEEP_FREE", 0)
    uuid = backend.creation.create(config, new_vm("web"))
    disk = Path(backend.vms.record(uuid).disks[0].path or "")
    write_mark(disk, b"A")
    backend.vms.power(uuid, "start")
    with pytest.raises(Conflict):
        backend.creation.prepare_export(uuid, tmp_path / "no.ova")

    begin = live_copy._begin

    def then_the_guest_writes(runtime: Runtime, uuid: str, actions: list[dict[str, Any]]) -> None:
        begin(runtime, uuid, actions)
        device = f"/machine/peripheral/{device_id('vda')}/virtio-backend"
        write = f'qemu-io -d {device} "write -P 66 0 64k"'
        said = runtime.execute(uuid, "human-monitor-command", **{"command-line": write})
        assert "wrote" in said or said == "", said

    monkeypatch.setattr(live_copy, "_begin", then_the_guest_writes)
    file = tmp_path / "web.ova"
    backend.creation.prepare_export(uuid, file, live=True)(Task("t", "backup"))
    found = backend.storage.read_appliance(file)
    copy = tmp_path / "copy.qcow2"
    backend.storage.convert_foreign(found.disks[0], copy, lambda _part: None)
    assert read_mark(copy) == b"A"
    assert backend.vms.record(uuid).active

    cancelled = Task("t", "backup")
    cancelled.cancel.set()
    with pytest.raises(Cancelled):
        backend.creation.prepare_export(uuid, tmp_path / "b.ova", live=True)(cancelled)
    assert [p.name for p in disk.parent.iterdir() if p.name.startswith(".")] == []
    assert not (tmp_path / "b.ova").exists()
    # Nothing of a copy stays in the VM: another one can be made.
    backend.creation.prepare_export(uuid, tmp_path / "c.ova", live=True)(Task("t", "backup"))
    backend.vms.power(uuid, "poweroff")
    assert read_mark(disk) == b"B"


def test_the_consoles_answer(backend: WindowsBackend, config: Config) -> None:
    uuid = backend.creation.create(config, new_vm("screen"))
    with pytest.raises(Conflict):
        backend.console.open_vnc(uuid)
    backend.vms.power(uuid, "start")
    with backend.console.open_vnc(uuid) as screen:
        screen.settimeout(20)
        assert screen.recv(12).startswith(b"RFB 003.")
    assert backend.display.info(uuid).live == ["vnc"]
    assert backend.guest_tools.agent_responds(uuid) is False


def test_vms_of_a_folder_are_brought_in(
    backend: WindowsBackend, config: Config, tmp_path: Path
) -> None:
    old = tmp_path / "old" / "lab" / "web"
    old.mkdir(parents=True)
    backend_disk = old / "web.qcow2"
    qemu_img("create", "-q", "-f", "qcow2", str(backend_disk), "1G")
    found = backend.scan.found(str(tmp_path / "old"))
    assert [(f.name, f.folder, f.known) for f in found] == [("web", "lab", None)]
    choices = [ScanChoice(found[0].id, "copy")]
    assert len(backend.scan.plan(config, str(tmp_path / "old"), choices)) == 1
    outcome = backend.scan.import_found(config, str(tmp_path / "old"), choices)
    assert (outcome.imported, outcome.failed) == (["web"], [])
    assert backend_disk.exists()
    assert backend.vms.summaries()[0].name == "web"


def test_automatic_start_is_told_to_the_session(
    backend: WindowsBackend, config: Config, system: FakeSystem, tmp_path: Path
) -> None:
    uuid = backend.creation.create(config, new_vm("early"))
    assert system.with_session == []
    backend.options.update(uuid, OptionsChange(autostart=True))
    assert system.with_session == [True]
    assert backend.start_automatic() == []
    assert backend.vms.running() == [(uuid, "early")]
    assert backend.start_automatic() == []  # already there: left alone
    backend.vms.power(uuid, "poweroff")
    backend.options.update(uuid, OptionsChange(autostart=False))
    assert system.with_session == [True, False]


def test_uninstalling_leaves_nothing_of_the_library(
    backend: WindowsBackend, config: Config, tmp_path: Path
) -> None:
    from kvmstudio.backend.types import UninstallChoices

    backend.creation.create(config, new_vm("gone"))
    settings = tmp_path / "kvm-studio"
    settings.mkdir()
    plan = backend.uninstall.plan(config, settings)
    assert [v.name for v in plan.vms] == ["gone"]
    choices = UninstallChoices(delete_vms=True, delete_networks=True, delete_settings=True)
    report = backend.uninstall.execute(config, choices, plan.plan_id, settings)
    assert (report.deleted_vms, report.failed_files) == (["gone"], [])
    assert sorted(report.deleted_networks) == ["kvmnet1", "kvmnet8"]
    assert not (tmp_path / "vms" / "KVM-Studio").exists()


def test_the_hypervisor_is_asked_for_once(backend: WindowsBackend, system: FakeSystem) -> None:
    assert backend.setup.account_access() == "not_member"
    assert backend.setup.grant_account_access() == "relogin"
    assert backend.setup.account_access() == "relogin"
    assert system.enabled == 1


def test_a_vm_uses_the_bridged_network(
    backend: WindowsBackend, system: FakeSystem, config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(wire, "available", lambda: None)
    monkeypatch.setattr(wire, "check", lambda _device, _own: None)
    system.cards = [Adapter("{1}", "Ethernet 2", "Gigabit", b"\2\0\0\0\0\1", False, True, True)]
    backend.networks.set_bridged("kvmnet0", "Ethernet 2")
    first = backend.creation.create(config, new_vm("one", nics=[NicChoice("kvmnet0", "e1000e")]))
    second = backend.creation.create(config, new_vm("two"))
    backend.networks.rename("kvmnet0", "Bridged0")
    card = backend.hardware.get(second).nics[0]
    backend.hardware.update_nic(second, card.mac, network="Bridged0")
    backend.hardware.add_nic(second, "Bridged0", "e1000e")
    for uuid, count in ((first, 1), (second, 2)):
        assert [n.network for n in backend.hardware.get(uuid).nics] == ["Bridged0"] * count
    with pytest.raises(NotFound):
        backend.hardware.add_nic(second, "kvmnet0", "e1000e")
