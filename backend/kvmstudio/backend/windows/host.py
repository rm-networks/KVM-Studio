"""The host: what it offers to VMs, and what it shows of itself."""

from __future__ import annotations

import functools
import logging
import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from ...config import Config
from ...i18n import t
from ..common.meters import CpuMeter, NetworkMeter
from ..common.ping import ping
from ..errors import BackendError, Unsupported
from ..types import (
    DEFAULTS,
    Check,
    DefaultNetwork,
    Drive,
    EnvironmentCheck,
    GroupState,
    HostHardware,
    HostInfo,
    HostNetwork,
    HostUsage,
    IsoAccess,
    KvmState,
    PciDevice,
    PciGroup,
    SharedFolder,
    UpdateWay,
    UsbDevice,
)
from . import updates
from .hardware import drive
from .networks import Networks
from .runtime import Runtime
from .store import Store
from .system import System

if TYPE_CHECKING:
    from ...services.tasks import Task

MIB = 1024 * 1024
log = logging.getLogger(__name__)


class Host:
    def __init__(self, system: System, runtime: Runtime, version: str, *, secure: bool) -> None:
        """secure: this QEMU has a TPM and the firmware of Secure Boot."""
        self._system = system
        self._runtime = runtime
        self._version = version
        self._secure = secure

    def info(self) -> HostInfo:
        return HostInfo(
            uri="qemu:///windows",
            hostname=self._system.release(),
            driver="QEMU",
            libvirt_version="",
            hypervisor_version=self._version,
        )

    def hardware(self) -> HostHardware:
        return HostHardware(
            cpus=os.cpu_count() or 1,
            cores=self._system.processor().cores,
            memory_mib=self._system.memory()[1] // MIB,
            disk_buses=["virtio", "scsi", "sata", "nvme"],
            nic_models=["virtio", "e1000e", "rtl8139", "vmxnet3"],
            uefi=True,
            secure_boot=self._secure,
            tpm=self._secure,
        )

    def kvm(self) -> KvmState | None:
        return None

    def memory_used_by_vms(self) -> int:
        return sum(self._system.process_memory(v.qmp.pid) for v in self._runtime.running())


class Platform:
    def __init__(self, system: System) -> None:
        self._system = system
        self._cpu = CpuMeter(system.cpu_times)
        self._network = NetworkMeter(system.traffic)
        self._processor = system.processor()

    def host_addresses(self) -> list[str]:
        return [str(i.ip) for _name, i in self._system.addresses() if not i.is_link_local]

    def usage(self, folder: Path) -> HostUsage:
        used, total = self._system.memory()
        disk = shutil.disk_usage(folder)
        return HostUsage(
            cpu_percent=round(self._cpu.percent(), 1),
            memory_used=used,
            memory_total=total,
            disk_used=disk.used,
            disk_total=disk.total,
            processor=self._processor,
            network=self._network.rates(),
            uptime=self._system.uptime(),
        )

    def listening_ports(self) -> dict[str, list[int]]:
        return self._system.listening_ports()

    def network_state(self) -> HostNetwork:
        return HostNetwork(self._system.addresses(), self._system.gateway())

    def ping(self, address: str) -> float | None:
        return ping(self._system.ping_program(), address)

    def open_lan_port(self, port: int) -> str | None:
        """Windows asks by itself, the first time a program listens for other computers."""
        del port
        return None

    def close_lan_port(self) -> None: ...

    def update_way(self) -> UpdateWay:
        return "setup"

    def update_command(self) -> str:
        return ""

    def update_progress(self) -> Literal["", "running", "failed"]:
        return ""

    def update_to(self, version: str) -> Callable[[Task], dict[str, Any]]:
        return functools.partial(updates.update, version)

    def work_when_closed(self, wanted: bool) -> None:
        self._system.work_when_closed(wanted)

    def environment_checks(self, config: Config, config_path: Path) -> list[EnvironmentCheck]:
        from .programs import find_programs

        results = [EnvironmentCheck("ok", t("check.config"), str(config_path))]
        try:
            found = find_programs()
            results.append(EnvironmentCheck("ok", "QEMU", str(found.qemu)))
        except Unsupported as exc:
            results.append(EnvironmentCheck("fail", "QEMU", exc.detail))
        fast = self._system.accelerator() is not None
        results.append(
            EnvironmentCheck(
                "ok" if fast else "warn",
                t("check.hypervisor"),
                t("check.hypervisor_on" if fast else "check.hypervisor_off"),
            )
        )
        location = config.storage.vm_default_location
        item = t("check.vm_folder")
        if location is None:
            results.append(EnvironmentCheck("warn", item, t("check.vm_folder_unset")))
        elif not location.is_dir():
            results.append(EnvironmentCheck("fail", item, t("check.missing", path=location)))
        else:
            results.append(EnvironmentCheck("ok", item, str(location)))
        for library in config.iso_libraries:
            ok = library.path.is_dir()
            message = str(library.path) if ok else t("check.missing", path=library.path)
            results.append(EnvironmentCheck("ok" if ok else "warn", library.name, message))
        return results

    def uninstall_in_terminal(self, config: Config) -> int:
        del config
        print(t("cli.uninstall_from_settings"))
        return 0


class Isos:
    """QEMU runs as the person: it reads what they read, there are no rights to grant."""

    def __init__(self, store: Store, runtime: Runtime) -> None:
        self._store = store
        self._runtime = runtime

    def access(self, path: str) -> IsoAccess:
        exists = Path(path).is_file()
        readable = exists and os.access(path, os.R_OK)
        return IsoAccess(path, None, readable, [] if exists else [("missing", path)])

    def fix_access(self, path: str) -> None:
        raise Unsupported("iso.no_access_fix", f"Change the rights of {path} in the Explorer")

    def cdroms(self, uuid: str) -> list[Drive]:
        machine = self._store.get(uuid)
        live = self._runtime.live(uuid)
        return [drive(d) for d in (live.machine if live else machine).drives("cdrom")]

    def declared_libraries(self) -> list[str] | None:
        return None

    def declare_library(self, path: Path) -> Path | None:
        del path
        return None

    def withdraw_library(self, path: Path) -> list[str]:
        del path
        return []


class Usb:
    """QEMU would need its own driver in place of the one Windows uses for the device."""

    def devices(self) -> list[UsbDevice]:
        return []

    def connect(self, uuid: str, bus: int, device: int) -> UsbDevice:
        raise Unsupported("usb.unsupported", "USB devices cannot be connected here")

    def disconnect(self, uuid: str, bus: int, device: int) -> None:
        raise Unsupported("usb.unsupported", "USB devices cannot be connected here")


class Pci:
    """Windows gives none of its devices away."""

    def groups(self) -> list[PciGroup]:
        return []

    def of_vm(self, uuid: str) -> list[PciDevice]:
        return []

    def add(self, uuid: str, group: int) -> None:
        raise Unsupported("pci.unsupported", "PCI devices cannot be given here")

    def remove(self, uuid: str, address: str) -> None:
        raise Unsupported("pci.unsupported", "PCI devices cannot be given here")


class Folders:
    """QEMU has no virtiofs on Windows."""

    def all(self, uuid: str) -> list[SharedFolder]:
        return []

    def add(
        self, config: Config, uuid: str, name: str, path: str, *, read_only: bool
    ) -> SharedFolder:
        raise Unsupported("folder.unsupported", "Folders cannot be shared here")

    def remove(self, uuid: str, name: str) -> None:
        raise Unsupported("folder.unsupported", "Folders cannot be shared here")


class Setup:
    def __init__(self, system: System, networks: Networks, host: Callable[[], HostInfo]) -> None:
        self._system = system
        self._networks = networks
        self._host = host
        self._enabled_now = False

    def account(self) -> str:
        return self._system.account()

    def host_checks(self) -> list[Check]:
        from .programs import find_programs

        try:
            find_programs()
        except Unsupported as exc:  # an antivirus can take them away
            return [Check("programs", "fail", exc.detail)]
        info = self._host()
        fast = self._system.accelerator() is not None
        return [
            Check("kvm", "ok" if fast else "warn", "" if fast else "hypervisor_off"),
            Check("libvirt", "ok", f"QEMU {info.hypervisor_version}"),
        ]

    def account_access(self) -> GroupState:
        """Whether VMs run at full speed: now, after a restart of Windows, or not."""
        if self._system.accelerator() is not None:
            return "member"
        return "relogin" if self._enabled_now else "not_member"

    def grant_account_access(self) -> GroupState:
        if self._system.accelerator() is not None:
            return "member"
        self._system.enable_hypervisor()
        self._enabled_now = True
        return "relogin"

    def default_networks(self) -> list[DefaultNetwork]:
        from ..types import DEFAULT_SUBNET_STARTS

        known = {n.name: n for n in self._networks.all()}
        plan = [self._networks.bridged_default()]
        for name, (kind, _number) in DEFAULTS.items():
            if name in known:
                plan.append(DefaultNetwork(name, kind, known[name].subnet, True))
            else:
                subnet = self._networks.free_subnet(DEFAULT_SUBNET_STARTS[name])
                plan.append(DefaultNetwork(name, kind, str(subnet), False))
        return plan

    def create_default_networks(self) -> list[str]:
        missing = [n for n in self.default_networks() if not n.exists and n.kind != "bridged"]
        for network in missing:
            self._networks.create_default(network.name)
        made = [n.name for n in missing]
        try:
            return [*self._networks.add_bridged_default(), *made]
        except BackendError as exc:
            # The first start goes on: the network editor says why when asked.
            log.warning("no bridged network: %s", exc)
            return made
