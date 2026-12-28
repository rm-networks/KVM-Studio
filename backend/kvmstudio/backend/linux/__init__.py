"""The Linux backend: QEMU/KVM driven through libvirt.

Everything specific to this platform lives under this package: libvirt and
its XML, qemu-img, the privileged helper and its polkit rules, the ACLs on
ISO folders, the firewall, systemd. libvirt stays the source of truth: the
VMs and networks are ordinary libvirt objects, usable in virt-manager and
virsh.
"""

from __future__ import annotations

from ..capabilities import Capabilities
from ..common.storage import Storage
from . import errors as _errors  # noqa: F401 - registers how libvirt errors read
from .connection import LibvirtConnection
from .console import Console
from .definition import (
    Creation,
    Disks,
    Folders,
    HardwareFacet,
    OptionsFacet,
    Pci,
    Scan,
    Snapshots,
    Usb,
)
from .display import Display
from .events import Events
from .guesttools import GuestTools
from .host import Host
from .isos import Isos
from .networking import Networks, Platform
from .setup import Setup
from .uninstall import Uninstall
from .vms import Vms

CAPABILITIES = Capabilities(
    name="libvirt",
    virtual_networks=True,
    snapshots=True,
    snapshots_with_memory=True,
    linked_clones=True,
    usb_passthrough=True,
    pci_passthrough=True,
    shared_folders=True,
    serial_console=True,
    account_setup=True,
    iso_access_fix=True,
    package_removal=True,
    suspend=True,
    network_addressing=True,
    dhcp_settings=True,
    bridged_network=True,
    routed_network=True,
    vlans=True,
    easy_install=True,
    dhcp_reservations=True,
    live_backup=True,
    remote_disk_copy=True,
    follow_disks=True,
    ssh_terminal=True,
)


class LinuxBackend:
    capabilities = CAPABILITIES

    def __init__(self, conn: LibvirtConnection) -> None:
        self.conn = conn
        self.host = Host(conn)
        self.vms = Vms(conn)
        self.storage = Storage()
        self.creation = Creation(conn)
        self.hardware = HardwareFacet(conn)
        self.disks = Disks(conn)
        self.options = OptionsFacet(conn)
        self.usb = Usb(conn)
        self.pci = Pci(conn)
        self.folders = Folders(conn)
        self.snapshots = Snapshots(conn)
        self.networks = Networks(conn)
        self.platform = Platform()
        self.isos = Isos(conn)
        self.scan = Scan(conn)
        self.console = Console(conn)
        self.display = Display(conn)
        self.guest_tools = GuestTools(conn)
        self.events = Events(conn)
        self.setup = Setup(conn)
        self.uninstall = Uninstall(conn)

    @classmethod
    def open(cls, uri: str) -> LinuxBackend:
        return cls(LibvirtConnection(uri))

    def close(self) -> None:
        self.conn.close()
