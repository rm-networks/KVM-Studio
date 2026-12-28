from __future__ import annotations

from typing import Literal

from fastapi import Request
from pydantic import BaseModel

from .. import APP_NAME, __version__
from ..auth.roles import only_vms
from ..backend.errors import Denied, Unavailable
from ..backend.types import KvmProblem, KvmState
from ..config import Hotkey, VmMouse, VmPointer
from ..context import Context, Mode
from ..errors import ApiException
from ..i18n import resolve


class Health(BaseModel):
    status: Literal["ok"] = "ok"


class LibvirtInfo(BaseModel):
    uri: str
    hostname: str
    driver: str
    libvirt_version: str
    hypervisor_version: str


class KvmInfo(BaseModel):
    """KVM on the host, checked at each start (kernel updates can break it)."""

    problem: KvmProblem | None
    kernel: str
    module: str


class UiPreferences(BaseModel):
    theme: Literal["system", "light", "dark"]
    language: Literal["en", "fr"]
    size_units: Literal["gb", "gib"]
    vm_tabs: bool
    clipboard_notice: bool
    tutorials: bool
    vm_pointer: VmPointer
    vm_pointer_always: bool
    vm_mouse: VmMouse
    # None: the default list of the interface.
    hotkeys: list[Hotkey] | None


class Features(BaseModel):
    """What the hypervisor of this computer offers: the interface hides the rest."""

    engine: str
    usb: bool
    suspend: bool
    snapshots_with_memory: bool
    network_addressing: bool
    dhcp_settings: bool
    bridged_network: bool
    routed_network: bool
    vlans: bool
    easy_install: bool
    # Devices and folders of the host in the settings of a VM.
    pci: bool
    shared_folders: bool
    dhcp_reservations: bool
    live_backup: bool
    remote_disk_copy: bool
    follow_disks: bool
    ssh_terminal: bool


class AppInfo(BaseModel):
    version: str
    mode: Mode
    # None while the hypervisor cannot be reached: the rest works without it.
    libvirt: LibvirtInfo | None
    features: Features
    ui: UiPreferences
    # Only for a QEMU connection (not the test driver).
    kvm: KvmInfo | None = None
    # A guest of LAN sharing sees no host settings (F-102).
    role: Literal["owner", "guest", "viewer"] = "owner"
    # Kept to some VMs: it makes, copies and deletes none.
    limited: bool = False


def health() -> Health:
    return Health()


def info(ctx: Context, request: Request) -> AppInfo:
    try:
        host = ctx.backend.host.info()
    except (Denied, Unavailable):
        host = None
    able = ctx.backend.capabilities
    return AppInfo(
        version=__version__,
        mode=ctx.mode,
        libvirt=LibvirtInfo(
            uri=host.uri,
            hostname=host.hostname,
            driver=host.driver,
            libvirt_version=host.libvirt_version,
            hypervisor_version=host.hypervisor_version,
        )
        if host
        else None,
        features=Features(
            engine=able.name,
            usb=able.usb_passthrough,
            pci=able.pci_passthrough,
            shared_folders=able.shared_folders,
            suspend=able.suspend,
            snapshots_with_memory=able.snapshots_with_memory,
            network_addressing=able.network_addressing,
            dhcp_settings=able.dhcp_settings,
            bridged_network=able.bridged_network,
            routed_network=able.routed_network,
            vlans=able.vlans and (host is None or host.vlans),
            easy_install=able.easy_install,
            dhcp_reservations=able.dhcp_reservations,
            live_backup=able.live_backup,
            remote_disk_copy=able.remote_disk_copy,
            follow_disks=able.follow_disks,
            ssh_terminal=able.ssh_terminal,
        ),
        ui=UiPreferences(
            theme=ctx.config.ui.theme,
            language=resolve(ctx.config.ui.language),
            size_units=ctx.config.ui.size_units,
            vm_tabs=ctx.config.ui.vm_tabs,
            clipboard_notice=ctx.config.ui.clipboard_notice,
            tutorials=ctx.config.ui.tutorials,
            vm_pointer=ctx.config.ui.vm_pointer,
            vm_pointer_always=ctx.config.ui.vm_pointer_always,
            vm_mouse=ctx.config.ui.vm_mouse,
            hotkeys=ctx.config.hotkeys,
        ),
        kvm=_kvm(state) if (state := ctx.backend.host.kvm()) is not None else None,
        role=getattr(request.state, "role", "owner"),
        limited=only_vms(request) is not None,
    )


def _kvm(state: KvmState) -> KvmInfo:
    module = state.module or ("kvm_amd" if state.vendor == "amd" else "kvm_intel")
    return KvmInfo(problem=state.problem, kernel=state.kernel, module=module)


class Restarting(BaseModel):
    restarting: Literal[True] = True


def restart(request: Request) -> Restarting:
    """Restart the whole app (after an interface mode change, for instance)."""
    on_restart = request.app.state.on_restart
    if on_restart is None:
        raise ApiException(409, "restart.unavailable", f"Restart {APP_NAME} by hand")
    on_restart()
    return Restarting()
