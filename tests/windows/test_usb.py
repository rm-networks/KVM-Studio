"""USB devices of the computer in a running VM, with a real QEMU and a made-up bus."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from kvmstudio.backend.errors import BackendError, Conflict, NotFound
from kvmstudio.backend.windows import WindowsBackend, usb
from kvmstudio.backend.windows.runtime import Runtime
from kvmstudio.backend.windows.system import Adapter
from kvmstudio.backend.windows.usb import HostUsb
from kvmstudio.config import Config

from .lab import FakeBus, FakeSystem, open_backend
from .test_backend import config, new_vm

__all__ = ["config"]

pytestmark = pytest.mark.skipif(
    shutil.which("qemu-system-x86_64") is None,
    reason="needs QEMU",
)
STICK = HostUsb(1, 200, 0x0951, 0x1666, "DataTraveler", 16 * 1024**3, ["E:"])
CARD = HostUsb(1, 201, 0x0BDA, 0x8153, "USB LAN", cards=["{CARD}"])


@pytest.fixture
def bus() -> FakeBus:
    return FakeBus()


@pytest.fixture
def backend(tmp_path: Path, bus: FakeBus) -> Iterator[WindowsBackend]:
    system = FakeSystem()
    backend = open_backend(tmp_path / "s", system, bus)
    backend.networks.restore_defaults()
    system.cards = [Adapter("{CARD}", "Ethernet 2", "USB LAN", b"\2" * 6, False, True, False, 7)]
    yield backend
    for uuid, _name in backend.vms.running():
        backend.vms.power(uuid, "poweroff")
    backend.close()


@pytest.fixture
def taken(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """QEMU given a tablet for the device, which this computer does not have."""
    asked: dict[str, Any] = {"attached": True}
    execute = Runtime.execute

    def then(self: Runtime, uuid: str, command: str, /, **given: Any) -> Any:
        if command == "device_add" and given["driver"] == "usb-host":
            asked.update(given)
            given = {"driver": "usb-tablet", "id": given["id"], "bus": given["bus"]}
        if command == "qom-get" and given["property"] == "attached":
            return asked["attached"]
        return execute(self, uuid, command, **given)

    monkeypatch.setattr(Runtime, "execute", then)
    return asked


def refused(backend: WindowsBackend, uuid: str, device: HostUsb) -> str:
    with pytest.raises(BackendError) as err:
        backend.usb.connect(uuid, device.bus, device.address)
    return err.value.code


def test_a_device_goes_to_a_vm_and_comes_back(
    backend: WindowsBackend, bus: FakeBus, config: Config, taken: dict[str, Any]
) -> None:
    bus.plugged = [CARD, STICK]
    uuid = backend.creation.create(config, new_vm("one"))
    assert refused(backend, uuid, STICK) == "usb.vm_off"
    other = backend.creation.create(config, new_vm("two"))
    for vm in (uuid, other):
        backend.vms.power(vm, "start")
    assert refused(backend, uuid, CARD) == "usb.in_use"
    assert refused(backend, uuid, HostUsb(9, 9, 0, 0, "")) == "usb.not_found"
    bus.busy = {"E:"}
    assert refused(backend, uuid, STICK) == "usb.drive_open"
    bus.busy = set()

    backend.usb.connect(uuid, 1, 200)
    assert (taken["hostbus"], taken["hostaddr"]) == (1, 200)
    assert (taken["vendorid"], taken["productid"]) == (0x0951, 0x1666)
    assert refused(backend, other, STICK) == "usb.in_vm"
    [stick, card] = backend.usb.devices()
    assert (stick.name, stick.disks) == ("DataTraveler", ["E:"])
    assert (stick.vm, stick.vm_name) == (uuid, "one")
    assert card.in_use == ["Ethernet 2"]
    with pytest.raises(Conflict) as err:
        backend.snapshots.check_new(uuid, "now", "", True)
    assert err.value.code == "snapshot.usb_connected"

    backend.usb.disconnect(uuid, 1, 200)
    assert backend.usb.devices()[0].vm is None
    with pytest.raises(NotFound):
        backend.usb.disconnect(uuid, 1, 200)
    assert backend.snapshots.check_new(uuid, "now", "", True) == "now"


def test_what_takes_the_place_of_an_unplugged_device_stays_with_the_computer(
    backend: WindowsBackend, bus: FakeBus, config: Config, taken: dict[str, Any]
) -> None:
    bus.plugged = [STICK]
    uuid = backend.creation.create(config, new_vm("one"))
    backend.vms.power(uuid, "start")
    backend.usb.connect(uuid, 1, 200)
    bus.plugged = []
    assert backend.usb.devices() == []
    assert usb.connected_to(backend._runtime, uuid) == []


def test_a_device_qemu_does_not_get_is_not_kept_in_the_vm(
    backend: WindowsBackend,
    bus: FakeBus,
    config: Config,
    taken: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(usb, "ATTACH_TIMEOUT", 0.3)
    bus.plugged, taken["attached"] = [STICK], False
    uuid = backend.creation.create(config, new_vm("one"))
    backend.vms.power(uuid, "start")
    assert refused(backend, uuid, STICK) == "usb.attach_failed"
    assert usb.connected_to(backend._runtime, uuid) == []
