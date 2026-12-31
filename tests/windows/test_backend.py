"""The Windows backend as the application uses it, with real QEMU processes."""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from kvmstudio.backend.common import live_space
from kvmstudio.backend.common.qemu_img import snapshot_names
from kvmstudio.backend.errors import BackendError, Conflict, NotFound, Unsupported
from kvmstudio.backend.types import NewVm, NicChoice, OptionsChange, ScanChoice
from kvmstudio.backend.windows import WindowsBackend, live_copy, qmp, runtime, wire
from kvmstudio.backend.windows.command import Sockets, build, device_id
from kvmstudio.backend.windows.runtime import Runtime
from kvmstudio.backend.windows.store import Card, Disk, Machine, from_json, to_json
from kvmstudio.backend.windows.system import Adapter
from kvmstudio.config import Config
from kvmstudio.services.tasks import Cancelled, Task

from .lab import FakeSystem, open_backend, programs
from .test_command import ENGINE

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


def _registers(backend: WindowsBackend, uuid: str) -> str:
    return str(backend._runtime.execute(uuid, "human-monitor-command",
                                        **{"command-line": "info registers"}))  # fmt: skip


@pytest.mark.parametrize("state", ["running", "paused"])
def test_a_vm_suspended_at_the_end_goes_on_at_its_next_start(
    backend: WindowsBackend, config: Config, state: str
) -> None:
    uuid = backend.creation.create(config, new_vm("asleep"))
    backend.vms.power(uuid, "start")
    backend.hardware.add_nic(uuid, "kvmnet8", "virtio")
    if state == "paused":
        time.sleep(1)
        backend.vms.power(uuid, "pause")
        before = _registers(backend, uuid)
    assert backend.vms.stop_running("suspend") == [("asleep", None)]
    assert backend._runtime.state(uuid) == "shutoff"
    assert backend.snapshots.all(uuid) == [], "nobody took a snapshot"
    assert backend.snapshots.lost(uuid) == []
    # Nothing else may write to its disks meanwhile.
    for change in (
        lambda: backend.disks.expand(config, uuid, "vda", 2),
        lambda: backend.disks.remove(config, uuid, "vda", delete_file=True),
        lambda: backend.snapshots.check_new(uuid, "now", "", False),
        lambda: backend.vms.set_template(uuid, True),
        lambda: backend.options.update(uuid, OptionsChange(tpm=True)),
    ):
        with pytest.raises(Conflict) as refused:
            change()
        assert refused.value.code == "vm.suspended"
    backend.vms.rename(uuid, "awake")
    backend.vms.power(uuid, "start")
    assert backend._runtime.state(uuid) == state
    if state == "paused":
        assert _registers(backend, uuid) == before
    machine = backend.store.get(uuid)
    assert machine.suspended is None
    assert len(machine.nics) == 2
    backend.vms.power(uuid, "poweroff")
    disk = Path(str(machine.drives("disk")[0].path))
    assert snapshot_names(disk) == set()


def test_a_saved_memory_that_cannot_be_read_does_not_hold_the_vm(
    backend: WindowsBackend, config: Config
) -> None:
    uuid = backend.creation.create(config, new_vm("lost"))
    backend.vms.power(uuid, "start")
    backend.vms.stop_running("suspend")
    machine = backend.store.get(uuid)
    disk = Path(str(machine.drives("disk")[0].path))
    qemu_img("snapshot", "-d", ".suspended", str(disk))
    with pytest.raises(BackendError) as failed:
        backend.vms.power(uuid, "start")
    assert failed.value.code == "vm.resume_failed"
    backend.vms.power(uuid, "start")
    assert backend._runtime.state(uuid) == "running"


def test_a_vm_with_a_saved_memory_goes_back_to_a_snapshot(
    backend: WindowsBackend, config: Config
) -> None:
    uuid = backend.creation.create(config, new_vm("back"))
    backend.snapshots.take(uuid, "first", "")
    backend.vms.power(uuid, "start")
    backend.vms.stop_running("suspend")
    backend.snapshots.revert(uuid, "first")
    machine = backend.store.get(uuid)
    assert machine.suspended is None
    assert snapshot_names(Path(str(machine.drives("disk")[0].path))) == {"first"}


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


def memory_of(backend: WindowsBackend, uuid: str, to: Path) -> bytes:
    """What the guest has in its first megabytes, where its firmware works."""
    backend._runtime.execute(uuid, "pmemsave", val=0, size=8 * 1024**2, filename=str(to))
    return to.read_bytes()


@pytest.mark.skipif(sys.platform == "win32", reason="needs the signals of Linux")
def test_a_slow_disk_does_not_leave_a_vm_paused(
    backend: WindowsBackend, config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    uuid = backend.creation.create(config, new_vm("slow"))
    backend.vms.power(uuid, "start")
    live = backend._runtime.live(uuid)
    assert live is not None
    monkeypatch.setattr(qmp, "TIMEOUT", 0.5)
    # QEMU answers nothing while it waits for the disk.
    os.kill(live.qmp.pid, signal.SIGSTOP)
    try:
        with pytest.raises(BackendError) as err:
            backend._runtime.execute(uuid, "query-status")
        assert err.value.code == "vm.no_answer"
    finally:
        threading.Timer(1.5, os.kill, (live.qmp.pid, signal.SIGCONT)).start()
    backend.snapshots.take(uuid, "slow", "")
    assert backend._runtime.state(uuid) == "running"
    assert [s.name for s in backend.snapshots.all(uuid)] == ["slow"]
    backend.vms.power(uuid, "poweroff")


def test_a_running_vm_is_kept_with_its_memory(
    backend: WindowsBackend, config: Config, tmp_path: Path
) -> None:
    uuid = backend.creation.create(config, new_vm("busy"))
    disk = Path(backend.vms.record(uuid).disks[0].path or "")
    write_mark(disk, b"A")
    backend.vms.power(uuid, "start")
    time.sleep(3)
    with pytest.raises(Conflict) as err:
        backend.snapshots.check_new(uuid, "now", "", False)
    assert err.value.code == "snapshot.memory_required"
    backend.vms.power(uuid, "pause")
    before = memory_of(backend, uuid, tmp_path / "before")
    backend.snapshots.take(uuid, backend.snapshots.check_new(uuid, "still", "", True), "")
    assert backend._runtime.state(uuid) == "paused"
    backend.vms.power(uuid, "resume")
    backend.snapshots.take(uuid, "going", "")
    assert backend._runtime.state(uuid) == "running"
    states = {s.name: s.state for s in backend.snapshots.all(uuid)}
    assert states == {"still": "paused", "going": "running"}

    backend.vms.power(uuid, "poweroff")
    write_mark(disk, b"B")
    backend.snapshots.revert(uuid, "still")
    assert backend._runtime.state(uuid) == "paused"
    assert memory_of(backend, uuid, tmp_path / "after") == before
    backend.snapshots.revert(uuid, "going")
    assert backend._runtime.state(uuid) == "running"
    backend.snapshots.delete(uuid, "going")
    backend.vms.power(uuid, "poweroff")
    assert read_mark(disk) == b"A"
    assert [s.name for s in backend.snapshots.all(uuid)] == ["still"]


def test_a_card_added_while_the_vm_runs_is_in_its_snapshot(
    backend: WindowsBackend, config: Config
) -> None:
    """The memory holds the devices where they are plugged: they must come back there."""
    uuid = backend.creation.create(config, new_vm("grown"))
    backend.vms.power(uuid, "start")
    backend.hardware.add_nic(uuid, "kvmnet8", "virtio")
    backend.snapshots.take(uuid, "two", "")
    backend.snapshots.revert(uuid, "two")
    assert backend._runtime.state(uuid) == "running"
    machine = backend.store.get(uuid)
    assert len(machine.nics) == 2
    assert (machine.started, machine.slots) == ({}, {}), "its next start has nothing to keep"


def test_a_device_removed_while_the_vm_runs_leaves_its_slot(tmp_path: Path) -> None:
    """The others stay where they are: the memory of the VM knows them there."""

    def places(machine: Machine) -> dict[str, str]:
        args = build(machine, ENGINE, Sockets(tmp_path, machine.uuid))
        found = [json.loads(a) for a in args if a.startswith("{")]
        return {d["id"]: d["bus"] for d in found if "bus" in d and "id" in d}

    machine = Machine(
        "f3a1c4a0-3c50-4f0b-9d0e-7d1a4b1f0001", "web", 256, 1, "pc-q35-11.2",
        disks=[Disk("vda", "virtio", "a", "qcow2"), Disk("vdb", "virtio", "b", "qcow2")],
        nics=[Card("52:54:00:00:00:01", "kvmnet8", "virtio")],
    )  # fmt: skip
    before = places(machine)
    machine.moved()
    del machine.disks[0]
    machine.disks.append(Disk("vdc", "virtio", "c", "qcow2"))
    machine.slots[device_id("vdc")] = "spare-0"
    after = places(from_json(to_json(machine)))
    assert before.pop(device_id("vda")) != after.pop(device_id("vdc")) == "spare-0"
    assert after == before
    assert places(machine.settled())[device_id("vdb")] == "port-1"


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


def test_a_guest_without_an_agent_is_left_alone(
    backend: WindowsBackend, config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    uuid = backend.creation.create(config, new_vm("silent"))
    backend.vms.power(uuid, "start")
    # Nobody there would read it: the connections would pile up.
    monkeypatch.setattr(runtime, "ask", lambda *_, **__: pytest.fail("the channel was used"))
    with pytest.raises(Conflict) as err:
        backend.guest_tools.ask_agent(uuid, "guest-exec", {"path": "sh"})
    assert err.value.code == "guest.no_agent"
    # Once a guest has opened it, it is asked.
    opened = [{"label": "agent", "frontend-open": True}]
    with monkeypatch.context() as patch:
        patch.setattr(Runtime, "execute", lambda *_, **__: opened)
        patch.setattr(runtime, "ask", lambda _channel, command, **given: (command, given))
        asked = backend.guest_tools.ask_agent(uuid, "guest-exec", {"path": "sh"})
    assert asked == ("guest-exec", {"timeout": 30.0, "path": "sh"})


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
    assert backend.options.get(uuid).video_models == ["virtio", "bochs"]
    with pytest.raises(Unsupported):
        backend.options.update(uuid, OptionsChange(video="qxl"))
    backend.options.update(uuid, OptionsChange(serial=True))
    assert backend.options.get(uuid).serial is True
    backend.options.update(uuid, OptionsChange(autostart=True))
    assert system.with_session == [True]
    assert backend.start_automatic() == []
    assert backend.vms.running() == [(uuid, "early")]
    assert backend.start_automatic() == []  # already there: left alone
    backend.vms.power(uuid, "poweroff")
    backend.options.update(uuid, OptionsChange(autostart=False))
    assert system.with_session == [True, False]


def test_virtualization_in_the_guest(backend: WindowsBackend, config: Config) -> None:
    """A Windows would start its own hypervisor: only when asked for."""
    linux = backend.creation.create(config, new_vm("penguin"))
    windows = backend.creation.create(config, replace(new_vm("glass"), profile="windows11"))
    assert backend.options.get(linux).nested is True
    assert backend.options.get(windows).nested is False
    assert backend.options.update(windows, OptionsChange(nested=True)) is False
    assert backend.options.get(windows).nested is True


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
