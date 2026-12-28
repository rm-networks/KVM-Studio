"""What a backend can do, declared rather than guessed.

The core asks "does this backend handle X?", never "are we on Linux?". A
capability that is False hides the matching feature, and an operation a
backend does not handle raises `Unsupported`.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Capabilities:
    # Short name shown in the status bar and in reports ("libvirt").
    name: str
    # Virtual networks the backend creates and edits (NAT, host-only, port forwarding).
    virtual_networks: bool = False
    # Snapshots, and snapshots that keep the memory of a running VM.
    snapshots: bool = False
    snapshots_with_memory: bool = False
    # Clones sharing the disk of their source.
    linked_clones: bool = False
    # USB devices of the host given to a running VM.
    usb_passthrough: bool = False
    # PCI devices of the host given to a VM.
    pci_passthrough: bool = False
    # Folders of the host shared with a VM.
    shared_folders: bool = False
    # Serial console of a VM.
    serial_console: bool = False
    # The account running KVM Studio may need to be granted access (first run).
    account_setup: bool = False
    # Rights on ISO folders the hypervisor's own account may need (first run, Preferences).
    iso_access_fix: bool = False
    # A running VM saved to disk, resumed at its next start.
    suspend: bool = False
    # This computer has a card of its own on the virtual networks, or not, as chosen.
    network_addressing: bool = False
    # The gateway a network announces is chosen, and a NAT may be without DHCP.
    dhcp_settings: bool = False
    # A network joining a card of this computer: the VMs are on its local network.
    bridged_network: bool = False
    # A network whose VMs are reached, without address translation, by a route.
    routed_network: bool = False
    # Cards of the VMs in VLANs (802.1Q).
    vlans: bool = False
    # A VM whose system installs itself.
    easy_install: bool = False
    # The disks of a running VM copied as they are at one instant.
    live_backup: bool = False
    # Addresses the DHCP server of a network keeps for a card.
    dhcp_reservations: bool = False
    # Disks of a Proxmox VE server copied to this computer (over SSH).
    remote_disk_copy: bool = False
    # Disks read while a VM uses them, and written part by part: a VM moves without stopping
    # for the whole copy, and with its snapshots.
    follow_disks: bool = False
    # A terminal of this computer that ssh can run in.
    ssh_terminal: bool = False
    # A package manager the uninstall assistant can call.
    package_removal: bool = False
