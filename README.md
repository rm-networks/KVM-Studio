# KVM Studio

KVM Studio is a virtual machine manager for Linux and Windows desktops, built on
QEMU. It brings a VM library, tabs, assistants and a virtual network
editor to administrators who build labs on their own computer: network and
security labs, multi-NIC firewalls, Windows Server, Linux, nested hypervisors.

On Linux, KVM Studio drives libvirt and keeps no database of its own. The VMs
and networks it creates are standard libvirt objects: they open in virt-manager
and `virsh`. On Windows, it runs QEMU directly with the hypervisor of Windows.
On both, VMs keep running when KVM Studio closes.

![Library](docs/screenshots/library.png)

## Features

- VM library with folders, tabs, and a New Virtual Machine assistant with
  profiles (Windows 11, Windows 10, Windows Server, Linux, firewall with three
  network cards and a serial console, nested hypervisor).
- Easy Install: Windows 11, Windows Server, Ubuntu Server, Debian and Fedora Server install
  themselves, without questions.
- ISO picker over read-only ISO libraries.
- Console with full screen, copy and paste of text, and a guest display that
  follows the window; serial console for firewalls and appliances. Several
  people can share the console of a VM. In a guest with GNOME on Wayland,
  copies do not reach the host.
- Virtual network editor: NAT, host-only and bridged networks, DHCP, NAT port
  forwarding, and a diagnosis in plain words. The host network applet stays free of KVM Studio's interfaces.
- Import of OVA and OVF files, and of VMDK, VDI, VHD, VHDX, QCOW2 and raw disks.
- Backups: whole copies on another disk, on demand or scheduled, while the VM runs, KVM Studio
  open or not.
- Labs: a folder of VMs that start in order.
- Snapshots (with or without the memory, by hand or automatic), clones, disks added, removed and
  expanded.
- On Linux: folders of the computer shared with a VM, and its USB and PCI devices given
  to one.
- Templates that only serve to make full or linked clones, and export of a VM
  to OVA, OVF or disk images.
- Proxmox VE and ESXi servers in the library: consoles, settings, new VMs,
  snapshots, networks and disc images.
- The KVM Studio of a colleague, shared on the local network, in the same
  library.
- VMs copied between this computer, Proxmox VE, ESXi and another KVM Studio, by drag
  and drop, with their checksums.
- Files and folders copied between the computer and a running VM.
- Processors, memory and disk of the host on the Home tab.
- Guest tools CD for Windows and Linux, started by the user in the guest.
- Interface in English and French.

| | |
|---|---|
| ![Console of a VM](docs/screenshots/console.png) | ![VM settings](docs/screenshots/vm-settings.png) |
| ![A Proxmox VE server](docs/screenshots/server.png) | ![Copy from another computer](docs/screenshots/copy.png) |
| ![Virtual network editor](docs/screenshots/network-editor.png) | ![New Virtual Machine assistant](docs/screenshots/new-vm-wizard.png) |
| ![Preferences, Interface](docs/screenshots/preferences.png) | ![About](docs/screenshots/about.png) |

## Installation

Packages are on the [releases page](https://github.com/rm-networks/KVM-Studio/releases):
a .rpm for Fedora, a .deb for Debian 13 and Ubuntu 26.04 LTS, and an installer
for Windows 10 and 11. Each release
carries a `SHA256SUMS` file; download it next to the package and check the
package first (the command prints `OK` for the downloaded file):

```bash
sha256sum --check --ignore-missing SHA256SUMS
```

On Debian, Ubuntu, Fedora and Arch Linux, a signed repository brings the updates with
those of the system: [docs/INSTALL.md](docs/INSTALL.md#package-repositories).

Fedora:

```bash
sudo dnf install ./kvm-studio-*.rpm
```

Debian and Ubuntu:

```bash
sudo apt install ./kvm-studio_*.deb
```

Arch Linux:

```bash
sudo pacman -U ./kvm-studio-*.pkg.tar.zst
```

Windows: run `kvm-studio-<version>-x64-setup.exe`. A few features do not exist
there (TPM and Secure Boot, USB devices, snapshots of the memory):
[docs/WINDOWS.md](docs/WINDOWS.md) lists them.

Details, removal and building from the sources: [docs/INSTALL.md](docs/INSTALL.md).

## First start

Start KVM Studio from the applications menu. A first-run assistant chooses the
language, checks the host, offers to add your account to the `libvirt` group,
then sets the VM folder, the ISO libraries, the interface mode and the first
virtual networks.

## Interface modes

- **Window mode** (default): a native window.
- **Web mode**: the same interface in a browser on the same computer, with an
  icon in the notification area.
- **Sharing on the local network** (in both modes): other computers reach the
  VMs over HTTPS with accounts you make, each with its password. They manage
  virtual machines, all of them or those you choose, or only look at them, and never reach
  the host.

The mode is chosen in Edit > Preferences > Interface.

## Security

The only component running as root is a small helper with a fixed list of
operations, each authorized by polkit. The interface runs as the user and
its server listens on 127.0.0.1 with a per-session token, plus HTTPS with
password-protected accounts when LAN sharing is on. See [SECURITY.md](SECURITY.md).

## Documentation

- [Guides](docs/GUIDES.md): first VM, networks, imports, copies, backups, troubleshooting
- [Installation](docs/INSTALL.md)
- [Configuration](docs/CONFIGURATION.md)
- [Interface](docs/INTERFACE.md)
- [Virtual networks](docs/NETWORKING.md)
- [Servers and other computers](docs/SERVERS.md)
- [KVM Studio on Windows](docs/WINDOWS.md)
- [Windows guests](docs/WINDOWS-GUESTS.md)
- [Limitations](docs/LIMITATIONS.md)
- [Tests](docs/TESTS.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Backends](docs/BACKENDS.md)
- [Specifications](docs/SPECIFICATIONS.md)

## Roadmap

See [docs/ROADMAP.md](docs/ROADMAP.md).

## License

MIT, see [LICENSE](LICENSE). Versions up to 1.2.7 were released under the GPL-3.0.
The installer for Windows also carries QEMU, Python, Qt and PyQt6, each under its own
licence (GPL and LGPL for some): they are listed in its `NOTICES.txt`.

## Notice

KVM Studio is a community project inspired by the interface and features of
VMware Workstation. It is not affiliated with VMware or Broadcom and uses none
of their code or artwork.
