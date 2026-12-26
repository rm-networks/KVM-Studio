"""The contract every backend keeps, checked on each of them.

The same tests run against the in-memory backend of the tests (always),
against the Linux backend on a private libvirt test driver (always), against
the Windows backend with real QEMU processes (when QEMU is installed), and
against the Linux backend on a real libvirt when KVMSTUDIO_CONTRACT_URI
names one (qemu:///session for instance): what they create there is named
test-contract-... and removed at the end. A new backend is validated by
adding it to BACKENDS.
"""

from __future__ import annotations

import os
import shutil
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from kvmstudio.backend import Backend, Conflict, Invalid, NotFound
from kvmstudio.backend.capabilities import Capabilities
from kvmstudio.backend.events import VmEvent
from kvmstudio.backend.types import NetworkSpec, NewVm, default_dhcp
from kvmstudio.config import Config, LibvirtSettings, StorageSettings

from ..backend.fake_backend import FakeBackend

REAL_URI = os.environ.get("KVMSTUDIO_CONTRACT_URI", "")
HAS_QEMU = shutil.which("qemu-system-x86_64") is not None
MISSING = "00000000-0000-4000-8000-0000000000ff"


def _fake(_tmp: Path) -> tuple[Backend, str]:
    backend = FakeBackend()
    backend.networks.restore_defaults()
    return backend, "kvmnet8"


def _libvirt_test(tmp: Path) -> tuple[Backend, str]:
    from kvmstudio.backend.linux import LinuxBackend

    from ..backend.characterization.recorder import NODE_XML

    node = tmp / "node.xml"
    node.write_bytes(NODE_XML.read_bytes())
    return LinuxBackend.open(f"test://{node}"), "default"


def _libvirt_real(_tmp: Path) -> tuple[Backend, str]:
    from kvmstudio.backend.linux import LinuxBackend

    backend = LinuxBackend.open(REAL_URI)
    networks = backend.networks.all()
    # A session connection has no network of its own: those tests are skipped.
    return backend, networks[0].name if networks else ""


def _windows(tmp: Path) -> tuple[Backend, str]:
    from ..windows.lab import open_backend

    backend = open_backend(tmp / "state")
    backend.networks.restore_defaults()
    return backend, "kvmnet8"


BACKENDS: dict[str, Callable[[Path], tuple[Backend, str]]] = {
    "fake": _fake,
    "libvirt-test": _libvirt_test,
    "libvirt": _libvirt_real,
    "windows": _windows,
}


@pytest.fixture(params=list(BACKENDS))
def subject(
    request: pytest.FixtureRequest, tmp_path: Path
) -> Iterator[tuple[Backend, Config, str]]:
    if request.param == "libvirt" and not REAL_URI:
        pytest.skip("set KVMSTUDIO_CONTRACT_URI to check a real libvirt")
    if request.param == "libvirt-test" and sys.platform == "win32":
        pytest.skip("no libvirt on Windows")
    if request.param == "windows" and not HAS_QEMU:
        pytest.skip("QEMU is not installed")
    backend, network = BACKENDS[request.param](tmp_path)
    (tmp_path / "data" / "KVM-Studio" / "VM").mkdir(parents=True)
    config = Config(
        libvirt=LibvirtSettings(uri=REAL_URI or "test:///default"),
        storage=StorageSettings(vm_default_location=tmp_path / "data"),
    )
    made_before = {r.uuid for r in backend.vms.records()}
    yield backend, config, network
    if request.param == "windows":
        for uuid, _name in backend.vms.running():
            backend.vms.power(uuid, "poweroff")
    # Only what the test made goes, and only on the real hypervisor.
    if request.param == "libvirt":
        for record in backend.vms.records():
            if record.uuid not in made_before and record.name.startswith("test-contract"):
                if record.active:
                    backend.vms.power(record.uuid, "poweroff")
                backend.vms.undefine(record.uuid, delete_nvram=True)
        for net in backend.networks.all():
            if net.name.startswith("test-contract"):
                backend.networks.delete(net.name)
    backend.close()


def new_vm(backend: Backend, config: Config, name: str = "test-contract-vm") -> str:
    vm = NewVm(
        name=name,
        folder="",
        profile="linux",
        iso=None,
        existing_disk=None,
        disk_gib=1,
        disk_bus="virtio",
        disk_format="qcow2",
        preallocate=False,
        memory_mib=256,
        vcpus=1,
        uefi=False,
    )
    return backend.creation.create(config, vm)


def test_it_says_what_it_can_do(subject: tuple[Backend, Config, str]) -> None:
    backend, _config, _net = subject
    assert isinstance(backend.capabilities, Capabilities)
    assert backend.capabilities.name


def test_the_host_describes_itself(subject: tuple[Backend, Config, str]) -> None:
    backend, _config, _net = subject
    assert backend.host.info().uri
    hardware = backend.host.hardware()
    assert hardware.cpus >= 1
    assert hardware.memory_mib > 0
    backend.events.ping()


def test_a_new_vm_is_listed(subject: tuple[Backend, Config, str]) -> None:
    backend, config, _net = subject
    uuid = new_vm(backend, config)
    record = backend.vms.record(uuid)
    assert record.name == "test-contract-vm"
    assert record.summary.state == "shutoff"
    assert not record.active
    assert uuid in {r.uuid for r in backend.vms.records()}
    assert uuid in {s.uuid for s in backend.vms.summaries()}


def test_a_name_taken_is_a_conflict(subject: tuple[Backend, Config, str]) -> None:
    backend, config, _net = subject
    new_vm(backend, config)
    with pytest.raises(Conflict):
        new_vm(backend, config)


def test_an_unknown_vm_is_not_found(subject: tuple[Backend, Config, str]) -> None:
    backend, _config, _net = subject
    with pytest.raises(NotFound):
        backend.vms.record(MISSING)
    with pytest.raises(NotFound):
        backend.hardware.get(MISSING)
    with pytest.raises(NotFound):
        backend.vms.power(MISSING, "start")
    with pytest.raises(NotFound):
        backend.snapshots.all(MISSING)


def test_power_actions(subject: tuple[Backend, Config, str]) -> None:
    backend, config, _net = subject
    uuid = new_vm(backend, config)
    backend.vms.power(uuid, "start")
    assert backend.vms.record(uuid).active
    assert (uuid, "test-contract-vm") in backend.vms.running()
    with pytest.raises(Conflict):
        backend.vms.power(uuid, "start")
    backend.vms.power(uuid, "poweroff")
    assert not backend.vms.record(uuid).active
    with pytest.raises(Conflict):
        backend.vms.power(uuid, "poweroff")


def test_rename_a_vm(subject: tuple[Backend, Config, str]) -> None:
    backend, config, _net = subject
    uuid = new_vm(backend, config)
    backend.vms.rename(uuid, "test-contract-renamed")
    assert backend.vms.record(uuid).name == "test-contract-renamed"


def test_kvm_studio_fields_are_kept(subject: tuple[Backend, Config, str]) -> None:
    backend, config, _net = subject
    uuid = new_vm(backend, config)
    backend.vms.set_metadata(uuid, folder="Lab/Firewalls")
    backend.vms.set_metadata(uuid, profile="firewall")
    metadata = backend.vms.record(uuid).metadata
    assert metadata["folder"] == "Lab/Firewalls"
    assert metadata["profile"] == "firewall"


def test_hardware_changes(subject: tuple[Backend, Config, str]) -> None:
    backend, config, network = subject
    if not network:
        pytest.skip("no network to plug a card into")
    uuid = new_vm(backend, config)
    backend.hardware.set_notes(uuid, "router of the lab")
    assert backend.vms.record(uuid).notes == "router of the lab"
    backend.hardware.set_cpu_memory(uuid, 512, 2)
    summary = backend.vms.record(uuid).summary
    assert (summary.memory_mib, summary.vcpus) == (512, 2)
    backend.hardware.set_cpu_memory(uuid, 512, 4, 2)
    found = backend.hardware.get(uuid)
    assert (found.vcpus, found.threads) == (4, 2)
    with pytest.raises(Invalid):
        backend.hardware.set_cpu_memory(uuid, 512, 3, 2)
    nic = backend.hardware.add_nic(uuid, network, "virtio")
    assert nic.mac in {n.mac for n in backend.hardware.get(uuid).nics}
    backend.hardware.remove_nic(uuid, nic.mac)
    assert nic.mac not in {n.mac for n in backend.hardware.get(uuid).nics}


def test_snapshots(subject: tuple[Backend, Config, str]) -> None:
    backend, config, _net = subject
    uuid = new_vm(backend, config)
    name = backend.snapshots.check_new(uuid, "clean", "", False)
    backend.snapshots.take(uuid, name, "before the change")
    assert [s.name for s in backend.snapshots.all(uuid)] == ["clean"]
    assert backend.vms.snapshot_count(uuid) == 1
    backend.snapshots.revert(uuid, "clean")
    backend.snapshots.delete(uuid, "clean")
    assert backend.snapshots.all(uuid) == []


def test_virtual_networks(subject: tuple[Backend, Config, str]) -> None:
    backend, _config, _net = subject
    if backend.host.info().uri.rstrip("/").endswith("/session"):
        pytest.skip("a session connection makes no bridged network")
    number = backend.networks.free_number()
    subnet = backend.networks.free_subnet(150)
    spec = NetworkSpec("host_only", subnet, True, default_dhcp(subnet))
    backend.networks.create("test-contract-net", number, spec, autostart=False)
    assert "test-contract-net" in {n.name for n in backend.networks.all()}
    assert backend.networks.bridges()["test-contract-net"]
    backend.networks.delete("test-contract-net")
    assert "test-contract-net" not in {n.name for n in backend.networks.all()}


def test_a_forgotten_vm_is_gone(subject: tuple[Backend, Config, str]) -> None:
    backend, config, _net = subject
    uuid = new_vm(backend, config)
    backend.vms.undefine(uuid, delete_nvram=False)
    with pytest.raises(NotFound):
        backend.vms.record(uuid)


class _Sink:
    def __init__(self) -> None:
        self.events: list[VmEvent] = []
        self.lost = threading.Event()

    def vm_event(self, event: VmEvent) -> None:
        self.events.append(event)

    def connection_lost(self) -> None:
        self.lost.set()


def test_changes_are_reported(subject: tuple[Backend, Config, str]) -> None:
    backend, config, _net = subject
    uuid = new_vm(backend, config)
    sink = _Sink()
    backend.events.subscribe(sink)
    try:
        backend.events.ping()  # the callbacks are on the connection from now on
        backend.vms.power(uuid, "start")
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if any(e.uuid == uuid and e.kind == "changed" for e in sink.events):
                break
            time.sleep(0.05)
        assert any(e.uuid == uuid and e.kind == "changed" for e in sink.events)
    finally:
        backend.events.unsubscribe(sink)
