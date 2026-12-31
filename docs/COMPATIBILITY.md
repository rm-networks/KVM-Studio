# Compatibility

What KVM Studio runs on, what runs in it, and how sure that is. Each line says one of:

- **tested**: tried on a real system, and written down in [TESTS.md](TESTS.md);
- **automatic**: tried by the CI at each change only;
- **expected**: nothing known stands in the way, and nobody wrote down a try. Tell us how it
  went with a [compatibility report](https://github.com/rm-networks/KVM-Studio/issues/new?template=compatibility.yml);
- **no**: does not work, or is not offered.

## The computer

| System | Package | State |
| --- | --- | --- |
| Fedora 45 | .rpm, repository | tested |
| Fedora 44 | .rpm, repository | automatic |
| Debian 13 | .deb, repository | tested |
| Ubuntu 26.04 LTS, Kubuntu | .deb, repository | tested |
| Ubuntu 24.04 LTS | Flatpak | expected. No VLANs: its libvirt is too old |
| Arch Linux | .pkg.tar.zst, repository | tested |
| Other Linux distributions, with libvirt | Flatpak | expected, with [fewer functions](LIMITATIONS.md#packages) |
| Windows 11 (25H2) | setup | tested |
| Windows 10 (1903 or later) | setup | tested |
| Windows Server 2025 | setup | automatic |
| macOS | | no |

| Hardware | State |
| --- | --- |
| Intel 64 bits with VT-x | tested |
| AMD 64 bits with AMD-V | expected on Linux. On Windows, automatic; several threads per core were not tried |
| Intel with AMX (Xeon of the 4th generation or later), Windows | tested: AMX is hidden from the VMs |
| ARM (Raspberry Pi, Snapdragon, Apple) | no |
| A computer without virtualization, or turned off in the firmware | Windows: in emulation, very slow. Linux: refused, with the reason |
| A computer that is itself a VM | tested on KVM. The outer hypervisor must offer nested virtualization. [Windows 11 and Server 2025 guests may freeze there](WINDOWS-GUESTS.md#when-this-computer-is-itself-a-virtual-machine) |
| Secure Boot of the computer | expected: KVM Studio adds no kernel module |
| Wi-Fi only | automatic: NAT and host-only networks. No bridged network |
| PCI device given to a VM | Linux with an IOMMU. Tested with emulated devices only, never with a graphics card |

Rule of thumb for the memory: 2 GB for the computer, plus that of the VMs that run together.
4 GB for each Windows 11 is a comfortable start.

## Guest systems

"Installs itself" means [Easy Install](GUIDES.md#a-system-that-installs-itself).

| Guest | On Linux | On Windows | Installs itself |
| --- | --- | --- | --- |
| Windows 11 (24H2) | tested | expected | yes |
| Windows 10 | tested | expected | yes |
| Windows Server 2025 | tested | tested | yes |
| Windows Server 2016 to 2022 | expected | expected | yes |
| Windows 8.1 and older | expected: "Other" profile, SATA disk, e1000e card | expected | no |
| Debian 13 | tested | expected | yes |
| Ubuntu Server 26.04 LTS | tested | expected | yes |
| Ubuntu Server 22.04, 24.04 LTS | expected | expected | yes |
| Fedora Server 44 | tested | expected | yes |
| Alpine Linux 3.25 | tested | automatic | no |
| MikroTik RouterOS CHR 7, imported | tested | expected | no |
| Other 64-bit Linux | expected | expected | no |
| OPNsense, pfSense, FreeBSD | expected: "Firewall" profile | expected | no |
| Proxmox VE 9, ESXi 9 inside a VM | expected: "Nested" profile | expected | no |
| macOS | no | no | no |
| Systems for ARM | no | no | no |

| In the guest | Windows | Linux |
| --- | --- | --- |
| Copy and paste | with the guest tools | Plasma and X11 desktops with `spice-vdagent`. Not GNOME on Wayland |
| Screen that follows the window | no | yes, with the tools |
| Files in and out, scripts, clean shutdown | with the guest agent | with `qemu-guest-agent` |
| Folder shared with a computer on Linux | with WinFsp | kernel 5.4 or later |
| Folder shared with a computer on Windows | with spice-webdavd | with `spice-webdavd` |
| TPM 2.0, Secure Boot | yes | yes |

## Functions of each version

| | Linux | Windows | Flatpak |
| --- | --- | --- | --- |
| NAT and host-only networks | yes | yes | yes |
| Bridged network, wired | yes | with Npcap | yes |
| VLANs, DHCP reservations | yes | yes | yes |
| Routed networks | yes | with Npcap | yes |
| Port forwarding | yes | yes | no |
| Snapshots, VM off | yes, [except UEFI on Debian, Ubuntu and Arch](LIMITATIONS.md#virtual-machines) | yes | as on Linux |
| Snapshots with the memory, automatic snapshots | the same | yes | the same, only while it is open |
| USB devices of the computer | yes | with [UsbDk](WINDOWS.md#usb-devices) | yes |
| Shared folders | yes | yes | yes |
| PCI devices | yes | no | yes |
| Virtual machines inside a VM | yes | [a setting of the VM](WINDOWS.md#virtual-machines-inside-a-vm) | yes |
| VMs suspended when KVM Studio closes | yes | yes | yes |
| TPM and Secure Boot | yes | yes | yes |
| Backups, on a schedule too | yes | yes | only while it is open |
| Proxmox VE and ESXi | yes | yes | yes |
| Moving a running VM, or its snapshots, to another system | yes | no | yes |

## Servers

| | State |
| --- | --- |
| Proxmox VE 9.3 | tested, alone and in a cluster |
| Proxmox VE 8 | expected |
| ESXi 9.0 | tested, with a licence that allows changes |
| ESXi 7, 8 | expected |
| ESXi under the free licence | looked at only: it refuses changes |
| vCenter | 9.0, with one ESXi host; moves between hosts with a simulator only (vcsim) |
| Proxmox Datacenter Manager 1.2 | tested, with one server |
| Another KVM Studio | the same version on both sides is best |

## Browsers

For the web mode and the sharing on the local network: a recent Chromium, Chrome, Edge or
Firefox. The window mode carries its own.
