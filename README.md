# KVM Studio

One window for the virtual machines of your computer and for those of your servers.

KVM Studio is two tools in one:

- **An advanced virtualization workstation**, on Linux and Windows. Virtual machines with
  several network cards, VLANs, routed and isolated networks, TPM and Secure Boot, snapshots,
  templates, clones, passthrough of devices, backups on a schedule.
- **A dashboard for hypervisors**. Proxmox VE and ESXi servers sit in the same library as your
  own virtual machines: open their consoles, change their settings, take snapshots, move
  virtual machines from one to the other by drag and drop.

It is made for people who build and run infrastructure: administrators, network and security
engineers, teachers, students, anyone with a lab at home. If you only need to try a system once
in a while, a simpler tool will do.

**[Website](https://rm-networks.fr/kvm-studio/)** | **[Try the demo in your browser](https://rm-networks.fr/kvm-studio/demo.html)**, nothing to install

![KVM Studio: local, Proxmox VE and ESXi virtual machines in one window](docs/screenshots/demo.gif)

## Install

[**Download the latest release**](https://github.com/rm-networks/KVM-Studio/releases/latest), then:

- **Fedora**: `sudo dnf install ./kvm-studio-*.rpm`
- **Debian 13, Ubuntu 26.04**: `sudo apt install ./kvm-studio_*.deb`
- **Arch Linux**: `sudo pacman -U ./kvm-studio-*.pkg.tar.zst`
- **Windows 10 and 11**: run `kvm-studio-<version>-x64-setup.exe`

Checking the files, updates and other distributions: [Installation](#installation).

## What you can do with it

**Build a whole network, not just a machine.** Draw it in the Network Lab Designer: drop
networks, pull cables to the virtual machines, give VLANs and reserved addresses. The designer
says what does not hold together, starts the lab in order, and saves it as one file.

![Network Lab Designer](docs/screenshots/designer.png)

**Import a ready-made lab.** Active Directory, company network with a firewall, Kubernetes
cluster, SOC, router between VLANs: the [lab library](labs/README.md) describes them, you give the
installation images, KVM Studio builds them. Yours can join the list.

**Run your servers from the same place.** Proxmox VE and ESXi, with clusters, storage, tasks,
backups, and virtual machines moved in every direction, running or not, with their snapshots.

**Act on many machines at once.** The script manager runs shell, Python, PowerShell or batch
scripts in local and remote guests, and shows what each one answers.

**Know why it fails.** Errors say what to do. Help > Diagnostics looks at the computer, the
networks and the guests, explains the blue screens of Windows, and writes a report without
names or addresses.

**Add what is missing.** Another hypervisor, a check, an action on a machine, a window
with your own HTML page: a [plugin](docs/PLUGINS.md) is a folder with a few lines of Python.

## How it compares

| | KVM Studio | Simple desktop tools | Web interface of a hypervisor |
| --- | --- | --- | --- |
| Virtual machines of this computer | yes | yes | no |
| Proxmox VE and ESXi servers side by side | yes | no | its own only |
| Networks drawn, VLANs, DHCP reservations, port forwarding | yes | little or none | partly |
| Whole labs in one file | yes | no | no |
| Copies between computer and servers | yes | no | no |
| Needs a dedicated machine | no | no | yes |

KVM Studio keeps no database of its own. On Linux it drives libvirt: the virtual machines and
networks it makes are standard ones, and still open in virt-manager and `virsh`. On Windows it
runs QEMU with the hypervisor of Windows. On both, they keep running when KVM Studio closes.

## Features

**Virtual machines**

- TPM 2.0 and Secure Boot, on Linux and on Windows.
- Library with folders and tabs; assistant with profiles for Windows 11, Windows 10, Windows
  Server, Linux, firewalls with several network cards, and nested hypervisors.
- Easy Install: Windows 11, Windows Server, Ubuntu Server, Debian and Fedora Server install
  themselves.
- Graphic and serial consoles, shared between several people; copy and paste, screen that
  follows the window, files copied in and out.
- Snapshots by hand or on a schedule, linked clones, templates, disks added and grown, backups
  of running machines.
- USB devices and folders of the computer given to a virtual machine; on Linux, PCI devices too.
- Import of OVA, OVF, VMDK, VDI, VHD, VHDX, QCOW2 and raw; export to OVA, OVF or images.

**Networks**

- NAT, host-only and bridged from the first start; isolated and routed ones; 802.1Q VLANs
  and trunks; DHCP with reservations; port forwarding; a diagnosis in plain words.
- Labs drawn, checked, started and stopped together, exported and imported.

**Servers and people**

- Proxmox VE and ESXi: consoles, settings, new virtual machines, snapshots, networks,
  files dropped on the server, files and text to and from its machines. vCenter and Proxmox
  Datacenter Manager [in part](docs/SERVERS.md#vcenter).
- The KVM Studio of a colleague, over HTTPS, in the same library.
- Accounts for other people, kept to the machines you choose, or to looking only.

**The application**

- Native window or web interface, in English and French, with short tutorials.
- An activity log, diagnostics, updates proposed at the start.

What does not work, or not everywhere, is written down:
[Compatibility](docs/COMPATIBILITY.md), [Limitations](docs/LIMITATIONS.md) and
[KVM Studio on Windows](docs/WINDOWS.md). What it costs in speed is
[measured](docs/BENCHMARKS.md).

Coming from VMware Workstation or VirtualBox? The [migration guide](docs/MIGRATION.md) moves
your virtual machines.

| | |
|---|---|
| ![A Proxmox VE server](docs/screenshots/server.png) | ![Console of a VM](docs/screenshots/console.png) |
| ![Scripts](docs/screenshots/scripts.png) | ![Diagnostics](docs/screenshots/diagnostics.png) |
| ![Copy from another computer](docs/screenshots/copy.png) | ![VM settings](docs/screenshots/vm-settings.png) |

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

Other distributions: a Flatpak drives the libvirt of the computer, with fewer functions than
the packages above ([docs/INSTALL.md](docs/INSTALL.md#flatpak)).

Windows: run `kvm-studio-<version>-x64-setup.exe`. Nearly everything works as on
Linux, except giving a PCI device to a VM, which QEMU cannot do on Windows:
[docs/WINDOWS.md](docs/WINDOWS.md) has the details.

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
- [Virtual networks and labs](docs/NETWORKING.md)
- [Lab library](labs/README.md): import a lab, share yours
- [Servers and other computers](docs/SERVERS.md)
- [KVM Studio on Windows](docs/WINDOWS.md)
- [Windows guests](docs/WINDOWS-GUESTS.md)
- [Coming from VMware Workstation or VirtualBox](docs/MIGRATION.md)
- [Compatibility](docs/COMPATIBILITY.md): computers, guest systems, servers
- [Benchmarks](docs/BENCHMARKS.md)
- [Plugins](docs/PLUGINS.md)
- [Limitations](docs/LIMITATIONS.md)
- [Tests](docs/TESTS.md)
- [Releases and security fixes](docs/RELEASES.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Backends](docs/BACKENDS.md)
- [Specifications](docs/SPECIFICATIONS.md)

## Help and feedback

Everything goes through the [issues](https://github.com/rm-networks/KVM-Studio/issues/new/choose),
in English or in French. The right form asks the right questions:

| You want to | Use |
| --- | --- |
| Say that something does not work | **Bug report**. Help > Diagnostics writes a report to join, without names or addresses |
| Ask for a function | **Feature request**: tell what you are trying to do, more than how |
| Tell that a system or a computer works, or not | **Compatibility report**: it goes into the [matrix](docs/COMPATIBILITY.md) |
| Ask a question, give your opinion | **Question or feedback** |
| Report a security problem | Never an issue: a [private report](https://github.com/rm-networks/KVM-Studio/security/advisories/new), see [SECURITY.md](SECURITY.md) |

Look at the [limitations](docs/LIMITATIONS.md) and the
[troubleshooting](docs/GUIDES.md#troubleshooting) first: the answer may be there. An issue
is closed when a version that fixes it is released, and the
[notes of that version](CHANGELOG.md) say so.

## Roadmap

See [docs/ROADMAP.md](docs/ROADMAP.md).

## About AI use

KVM Studio is designed, directed and tested by a systems and network administrator. Much of
the code was written with the help of AI tools. Bug reports and code reviews are welcome,
especially on the privileged helper.

## License

The code of KVM Studio is under the MIT license, see [LICENSE](LICENSE). Versions up to
1.2.7 were released under the GPL-3.0.

The icons are those of [Breeze](https://invent.kde.org/frameworks/breeze-icons), by the KDE
community, under the LGPL, version 3 or later: see [licenses](licenses).

The installer for Windows and the Flatpak also carry PyQt6, which is under the GPL-3.0:
KVM Studio as they distribute it, together with PyQt6, is under the
[GPL-3.0](licenses/GPL-3.0.txt). The code of KVM Studio taken alone stays under the MIT
license. The other programs they carry, such as QEMU and Python, keep their own licenses:
those of the installer for Windows are listed in its `NOTICES.txt`, with the addresses of
their sources. The packages for Fedora, Debian, Ubuntu and Arch Linux do not carry PyQt6:
the system provides it.

## Notice

KVM Studio is a community project inspired by the interface and features of
VMware Workstation. It is not affiliated with VMware or Broadcom and uses none
of their code or artwork.
