"""The Windows backend: QEMU driven directly, accelerated by the hypervisor of Windows.

There is no libvirt on Windows. This package keeps the VMs and networks in
files of the user's profile, starts one QEMU process per VM and talks to it
on local sockets only that person can open. Everything runs without
administrator rights; only turning the hypervisor of Windows on needs them.

The Windows calls are all in win32.py: the rest also runs on Linux, where the
tests drive it with real QEMU processes.
"""

from __future__ import annotations

import ipaddress
import os
from pathlib import Path

from ...config import Config
from ..capabilities import Capabilities
from ..common import qemu_img, uninstalling
from ..common.storage import Storage
from ..errors import BackendError, Unsupported
from ..events import EventSink
from ..types import UninstallChoices, UninstallPlan, UninstallReport
from .command import Engine
from .console import Console, Display
from .creation import Creation
from .disks import Disks
from .folders import Folders
from .guest_tools import GuestTools
from .hardware import HardwareOf
from .host import Host, Isos, Pci, Platform, Setup
from .networks import Networks
from .options import OptionsOf
from .programs import Programs, version_of
from .runtime import Runtime
from .scan import Scan
from .snapshots import Snapshots
from .store import Machine, Store
from .system import System
from .usb import HostBus, Usb
from .vms import Vms

CAPABILITIES = Capabilities(
    name="qemu",
    virtual_networks=True,
    snapshots=True,
    snapshots_with_memory=True,
    linked_clones=True,
    live_backup=True,
    bridged_network=True,
    dhcp_settings=True,
    routed_network=True,
    vlans=True,
    dhcp_reservations=True,
    usb_passthrough=True,
    easy_install=True,
    serial_console=True,
    account_setup=True,
    suspend=True,
    remote_disk_copy=True,
    shared_folders=True,
)


class Events:
    def __init__(self, runtime: Runtime) -> None:
        self._runtime = runtime

    def subscribe(self, sink: EventSink) -> None:
        self._runtime.subscribe(sink)

    def unsubscribe(self, sink: EventSink) -> None:
        self._runtime.unsubscribe(sink)

    def ping(self) -> None:
        """Nothing to reach: the VMs are processes of this computer."""


class Uninstall:
    """The Windows uninstaller removes the program; this removes what it made."""

    def __init__(self, backend: WindowsBackend) -> None:
        self._backend = backend

    def plan(self, config: Config, settings_dir: Path | None = None) -> UninstallPlan:
        return uninstalling.plan(self._backend, config, settings_dir)

    def execute(
        self,
        config: Config,
        choices: UninstallChoices,
        plan_id: str,
        settings_dir: Path | None = None,
    ) -> UninstallReport:
        current = self.plan(config, settings_dir)
        return uninstalling.execute(self._backend, config, choices, current, plan_id, settings_dir)

    def installed_from_package(self) -> bool:
        return False

    def package_present(self) -> bool:
        return True

    def removal_failed(self) -> bool:
        return False

    def package_command(self) -> str:
        return ""

    def remove_package(self) -> None:
        raise Unsupported("uninstall.from_settings", "Remove KVM Studio in the Settings of Windows")


# The processor of the computer, without AMX: on the Intel processors that have it,
# QEMU announces it but not the state that goes with it, and Linux stops at once.
HOST_CPU = "host,-amx-tile,-amx-int8,-amx-bf16,-amx-fp16"


class WindowsBackend:
    capabilities = CAPABILITIES

    def __init__(
        self, folder: Path, programs: Programs, system: System, bus: HostBus, cpu: str = ""
    ) -> None:
        """folder: the private folder of the person's profile that keeps everything."""
        run = folder / "run"
        run.mkdir(parents=True, exist_ok=True)
        qemu_img.location = programs.qemu_img
        version = version_of(programs.qemu)

        def engine() -> Engine:
            accelerator = system.accelerator()
            if accelerator is None:
                accelerator, model = "tcg", "max"
            else:
                model = cpu or HOST_CPU
            return Engine(
                accelerator,
                model,
                programs.firmware,
                programs.secure_firmware,
                programs.secure_variables,
                # "AMD64 Family 25 Model 33 Stepping 2, AuthenticAMD"; the emulated CPU has not it.
                amd=accelerator != "tcg"
                and os.environ.get("PROCESSOR_IDENTIFIER", "").endswith("AuthenticAMD"),
            )

        def subnets() -> list[tuple[str, ipaddress.IPv4Network]]:
            return [(name, interface.network) for name, interface in system.addresses()]

        qemu = str(programs.qemu)
        store = Store(folder / "vms")

        def running() -> list[Machine]:
            return [v.machine for v in self._runtime.running()]

        networks = Networks(
            folder / "networks.json", run, qemu, store, running, subnets, system.adapters
        )
        self._runtime = runtime = Runtime(store, run, qemu, engine, networks)
        self._system = system
        self._with_session = any(m.autostart for m in store.all())
        store.on_change = self._changed
        self._networks = networks
        self.store = store
        self.host = Host(system, runtime, version, secure=programs.secure_firmware.is_file())
        self.vms = Vms(store, runtime)
        self.storage = Storage()
        self.creation = Creation(
            store, runtime, networks, lambda: "pc-q35-" + ".".join(version.split(".")[:2])
        )
        self.hardware = HardwareOf(store, runtime, networks)
        self.disks = Disks(store, runtime, self.vms)
        self.options = OptionsOf(store, runtime)
        self.usb = Usb(runtime, bus, system.adapters)
        self.pci = Pci()
        self.folders = Folders(store, runtime)
        self.snapshots = Snapshots(store, runtime, self.vms)
        self.networks = networks
        self.platform = Platform(system)
        self.isos = Isos(store, runtime)
        self.scan = Scan(store, self.creation, networks)
        self.console = Console(store, runtime)
        self.display = Display(store, runtime)
        self.guest_tools = GuestTools(store, runtime, self.hardware)
        self.events = Events(runtime)
        self.setup = Setup(system, networks, self.host.info)
        self.uninstall = Uninstall(self)
        runtime.find_running()
        networks.find_running()

    def _changed(self, uuid: str, gone: bool) -> None:
        self._runtime.tell(uuid, "removed" if gone else "changed")
        wanted = any(m.autostart for m in self.store.all())
        if wanted != self._with_session:
            self._with_session = wanted
            self._system.start_with_session(wanted)

    def start_automatic(self) -> list[str]:
        """Start the VMs meant to start with the session; those that did not."""
        failed = []
        for machine in self.store.all():
            if machine.autostart and not self._runtime.active(machine.uuid):
                try:
                    self.vms.power(machine.uuid, "start")
                except BackendError as exc:
                    failed.append(f"{machine.name}: {exc.detail}")
        return failed

    def close(self) -> None:
        """Let go of the VMs, which go on running."""
        # Whoever finds a VM must find its networks too.
        self._networks.close()
        self._runtime.close()
