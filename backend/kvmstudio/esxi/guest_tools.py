"""The guest tools of a VM of an ESXi server.

The server has an installer for Windows only, on a CD of its own. A Linux
guest gets open-vm-tools from its distribution.
"""

from __future__ import annotations

from ..backend.types import GuestFamily, GuestToolsState
from ..errors import ApiException
from ..pve.vms import RemoteVm
from .client import EsxiClient, Fault
from .vms import vm_ref

LINUX_COMMAND = (
    "p='open-vm-tools-desktop wl-clipboard xclip'; "
    "sudo apt install $p || sudo dnf install $p || sudo zypper install $p"
)
_LINUX = ("linux", "debian", "ubuntu", "rhel", "centos", "fedora", "sles", "suse", "photon")


def _read(client: EsxiClient, vm: RemoteVm) -> tuple[str, bool, bool, str]:
    """Its system as set, if its tools answer, if the CD of the server is in, its kind as told."""
    names = (
        "config.guestId",
        # Later than its tools running: Windows takes a while.
        "guest.guestOperationsReady",
        "runtime.toolsInstallerMounted",
        "guest.guestFamily",
    )
    found = client.get(vm_ref(vm), *names)
    system, ready, mounted, told = (
        found[name].text or "" if name in found else "" for name in names
    )
    return system.lower(), ready == "true", mounted == "true", told


def responds(client: EsxiClient, vm: RemoteVm) -> bool:
    return _read(client, vm)[1]


def state(client: EsxiClient, vm: RemoteVm) -> GuestToolsState:
    system, ready, mounted, told = _read(client, vm)
    family: GuestFamily | None = None
    if system.startswith("win") or told == "windowsGuest":
        family = "windows"
    elif any(name in system for name in _LINUX) or told == "linuxGuest":
        family = "linux"
    return GuestToolsState(
        active=vm.state == "running",
        family=family,
        agent=ready,
        inserted=mounted,
        virtio_win=None,
        virtio_state="ok",  # nothing to add to the CD
        linux_command=LINUX_COMMAND,
    )


def insert(client: EsxiClient, vm: RemoteVm) -> None:
    """Puts the CD of the server in, which it chooses by the system set for the VM."""
    if vm.state != "running":
        raise ApiException(409, "guest.no_tools", "the VM is not running")
    try:
        client.call("MountToolsInstaller", vm_ref(vm))
    except Fault as exc:
        raise ApiException(409, "guest.no_tools_cd", exc.detail) from exc


def eject(client: EsxiClient, vm: RemoteVm) -> None:
    if _read(client, vm)[2]:
        client.call("UnmountToolsInstaller", vm_ref(vm))
