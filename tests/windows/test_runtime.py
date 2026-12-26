"""VMs started, stopped and found again, with real QEMU processes."""

from __future__ import annotations

import shutil
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from uuid import uuid4

import pytest

from kvmstudio.backend import BackendError, Conflict
from kvmstudio.backend.common import qemu_img
from kvmstudio.backend.events import VmEvent
from kvmstudio.backend.types import DirectBoot
from kvmstudio.backend.windows import command
from kvmstudio.backend.windows.command import Engine
from kvmstudio.backend.windows.runtime import Runtime
from kvmstudio.backend.windows.store import Card, Disk, Machine, Store
from kvmstudio.backend.windows.vms import Vms

QEMU = shutil.which("qemu-system-x86_64")
pytestmark = pytest.mark.skipif(QEMU is None, reason="QEMU is not installed")


class Wires:
    def __init__(self) -> None:
        self.plugged: list[str] = []
        self.refuse = False

    def plug(self, card: Card) -> None:
        if self.refuse and self.plugged:
            raise Conflict("net.inactive", "stopped")
        self.plugged.append(card.mac)

    def unplug(self, card: Card) -> None:
        self.plugged.remove(card.mac)


class Heard:
    def __init__(self) -> None:
        self.events: list[VmEvent] = []
        self._changed = threading.Condition()

    def vm_event(self, event: VmEvent) -> None:
        with self._changed:
            self.events.append(event)
            self._changed.notify_all()

    def connection_lost(self) -> None: ...

    def until(self, ready: Callable[[], bool]) -> bool:
        with self._changed:
            return self._changed.wait_for(ready, 15)


class Lab:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.store = Store(folder / "vms")
        self.wires = Wires()
        self.runtime = self.open()
        self.heard = Heard()
        self.runtime.subscribe(self.heard)

    def open(self) -> Runtime:
        engine = Engine("tcg", "max", Path("/nowhere.fd"), Path("/secure.fd"), Path("/secure.json"))
        (self.folder / "r").mkdir(exist_ok=True)
        return Runtime(self.store, self.folder / "r", str(QEMU), lambda: engine, self.wires)

    def add(self, **values: object) -> Machine:
        given = {"uuid": str(uuid4()), "name": "web", "memory_mib": 64, "vcpus": 1}
        machine = Machine(**{"machine": "q35", **given, **values})  # type: ignore[arg-type]
        self.store.add(machine)
        return machine


@pytest.fixture
def lab(tmp_path: Path) -> Iterator[Lab]:
    lab = Lab(tmp_path)
    yield lab
    again = lab.open()
    lab.runtime.close()
    again.find_running()
    for live in again.running():
        again.stop(live.machine.uuid)


def cards(count: int) -> list[Card]:
    return [Card(f"52:54:00:00:00:0{i}", "kvmnet8", "virtio") for i in range(count)]


def test_a_vm_starts_and_powers_off(lab: Lab) -> None:
    vm = lab.add(nics=cards(2))
    assert lab.runtime.state(vm.uuid) == "shutoff"
    lab.runtime.power(vm.uuid, "start")
    assert lab.runtime.state(vm.uuid) == "running"
    assert len(lab.wires.plugged) == 2
    lab.runtime.power(vm.uuid, "poweroff")
    assert lab.runtime.state(vm.uuid) == "shutoff"
    assert lab.wires.plugged == []
    assert {e.kind for e in lab.heard.events} == {"changed"}


def test_a_kernel_given_once(lab: Lab, tmp_path: Path) -> None:
    vm = lab.add()
    kernel, initrd = tmp_path / "vmlinuz", tmp_path / "initrd"
    kernel.write_bytes(bytes(4096))
    initrd.write_bytes(bytes(16))
    args = command.direct_boot(DirectBoot(kernel, initrd, "autoinstall"))
    assert args[args.index("-append") + 1] == "autoinstall"
    vms = Vms(lab.store, lab.runtime)
    vms.power(vm.uuid, "start")
    vms.press_enter(vm.uuid)
    vms.power(vm.uuid, "poweroff")
    assert not vms.ended_by_itself(vm.uuid)
    vms.power(vm.uuid, "start")
    lab.runtime.execute(vm.uuid, "quit")
    assert lab.runtime.wait_end(vm.uuid, 15)
    assert vms.ended_by_itself(vm.uuid)


def test_the_wrong_state_is_a_conflict(lab: Lab) -> None:
    vm = lab.add()
    with pytest.raises(Conflict):
        lab.runtime.power(vm.uuid, "shutdown")
    lab.runtime.power(vm.uuid, "start")
    with pytest.raises(Conflict):
        lab.runtime.power(vm.uuid, "start")


def test_another_instance_does_not_start_it_twice(lab: Lab) -> None:
    vm = lab.add()
    lab.runtime.power(vm.uuid, "start")
    with pytest.raises(Conflict):
        lab.open().power(vm.uuid, "start")
    assert lab.runtime.execute(vm.uuid, "query-status")["status"] == "running"


def test_a_vm_of_another_instance_is_left_alone(lab: Lab) -> None:
    vm = lab.add()
    lab.runtime.power(vm.uuid, "start")
    other = lab.open()
    other.find_running()
    assert not other.active(vm.uuid)
    assert lab.runtime.execute(vm.uuid, "query-status")["status"] == "running"


def test_vms_outlive_the_application(lab: Lab) -> None:
    vm = lab.add(nics=cards(1))
    lab.runtime.power(vm.uuid, "start")
    lab.runtime.close()
    with lab.store.edit(vm.uuid) as edited:
        edited.memory_mib = 512
    again = lab.open()
    again.find_running()
    assert again.state(vm.uuid) == "running"
    live = again.live(vm.uuid)
    assert live is not None
    assert live.machine.memory_mib == 64, "what runs, not what the next start will use"
    again.stop(vm.uuid)
    assert lab.wires.plugged == []


def test_the_end_of_a_vm_is_noticed(lab: Lab) -> None:
    vm = lab.add()
    lab.runtime.power(vm.uuid, "start")
    lab.heard.events.clear()
    live = lab.runtime.live(vm.uuid)
    assert live is not None
    live.qmp.execute("quit")
    assert lab.heard.until(lambda: lab.runtime.state(vm.uuid) == "shutoff")


def test_a_reset_is_not_a_reboot_of_the_guest(lab: Lab) -> None:
    vm = lab.add()
    lab.runtime.power(vm.uuid, "start")
    lab.runtime.power(vm.uuid, "reset")
    lab.runtime.power(vm.uuid, "poweroff")
    assert "rebooted" not in {e.kind for e in lab.heard.events}


def test_a_failed_start_tells_why_and_leaves_nothing(lab: Lab) -> None:
    disk = Disk("vda", "virtio", str(lab.folder / "absent.qcow2"), "qcow2")
    vm = lab.add(disks=[disk], nics=cards(1))
    with pytest.raises(BackendError) as failure:
        lab.runtime.power(vm.uuid, "start")
    # Windows says it in its own words.
    assert failure.value.code in ("vm.file_missing", "libvirt.error")
    assert "absent.qcow2" in failure.value.detail
    assert lab.runtime.state(vm.uuid) == "shutoff"
    assert lab.wires.plugged == []


def test_a_stopped_network_keeps_the_vm_off(lab: Lab) -> None:
    vm = lab.add(nics=cards(2))
    lab.wires.refuse = True
    with pytest.raises(Conflict):
        lab.runtime.power(vm.uuid, "start")
    assert lab.wires.plugged == []


def test_uefi_variables_are_made_once(lab: Lab) -> None:
    nvram = lab.folder / "web_VARS.fd"
    vm = lab.add(nvram=str(nvram))
    with pytest.raises(BackendError):  # no firmware in this lab: QEMU refuses, after they are made
        lab.runtime.power(vm.uuid, "start")
    info = qemu_img.image_info(nvram, "qcow2")
    assert info is not None
    assert info["virtual-size"] == 540672
    before = nvram.stat().st_mtime_ns
    with pytest.raises(BackendError):
        lab.runtime.power(vm.uuid, "start")
    assert nvram.stat().st_mtime_ns == before
