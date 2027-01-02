# Limitations

What KVM Studio 1.3.8 does not do, or only in part. The differences of the Windows
version are in [WINDOWS.md](WINDOWS.md#what-differs-from-linux).

## Virtual machines

- A copy to a server or to another computer, and an export, leave the state of the TPM
  behind. A Windows with BitLocker asks for its recovery key. Keep that key in any case.
- A backup holds the state of the TPM and the UEFI variables since 1.2.7. Older backups do
  not. The UEFI variables only suit the firmware they come from: restored on a computer
  with another one, the VM starts with new ones, and KVM Studio says so. A TPM kept with a
  secret of libvirt is not saved.
- A TPM made on a recent system (libtpms 0.10: Fedora 45, KVM Studio for Windows) cannot be
  read by an older one (libtpms 0.9, as on Debian 13). Restored there, the VM gets a new TPM, and
  KVM Studio says so before: a Windows with BitLocker asks for its recovery key.
- The state of the TPM in a backup is not encrypted: whoever reads the backup has the disk
  and its keys. Keep it where only you can read.
- With KVM Studio closed, scheduled backups and automatic snapshots take an open session
  (or `loginctl enable-linger` on Linux) and an installed package. They start up to fifteen
  minutes late.
- Snapshots are inside the qcow2 disk: none on raw disks, none on a VM whose disks
  back linked clones.
- On Debian, Ubuntu and Arch Linux, no snapshot of a VM with UEFI, Windows 11 included. libvirt
  takes them only when the UEFI variables are in the qcow2 format, and the UEFI these
  distributions package keeps them raw. A VM with a BIOS has its snapshots, and backups work for
  all. Fedora and Windows are not concerned.
- With a QEMU older than 10.1 (Debian 13), a running VM that has copy and paste takes no
  snapshot, automatic ones included, and is not suspended: QEMU refuses.
- A VM with 3D acceleration, or with a PCI device of this computer, cannot be suspended: QEMU cannot
  save the state of either. When KVM Studio closes, it says so and leaves the VM running.
- On Windows, the graphics card of a VM is virtio or the standard one. The others are for Linux.
- With "None" as its graphics card, a VM has no picture in the console.
- On Windows, threads per core are given to a VM on computers with an Intel CPU. With an
  AMD CPU it was not tried.
- On Windows, a VM with Secure Boot or a TPM made by KVM Studio 1.2.8 or older stays as it
  was: turn them on in its settings while it is off.
- On Windows, USB devices need UsbDk, installed apart, and PCI devices are not passed to a VM.
- On Windows, a running VM stands still while its memory is written to a snapshot, and its USB
  devices have to be disconnected first. That snapshot opens only on the same computer, with
  the hypervisor of Windows on.
- A PCI device needs an IOMMU (VT-d, AMD-Vi). Devices the CPU does not isolate
  from each other go together, and a group this computer uses is refused. The graphics
  card of the main screen is never given.
- KVM Studio does not hide from a graphics driver that it runs in a VM.
- When this computer is itself a VM, Windows 11 and Windows Server 2025 can freeze in it:
  see [WINDOWS-GUESTS.md](WINDOWS-GUESTS.md#when-this-computer-is-itself-a-virtual-machine).
- Easy Install covers Windows 11, Windows 10, Windows Server, Ubuntu Server 22.04 or
  later, Debian (netinst or DVD image) and Fedora Server, in 64 bits. Live images and
  other systems are installed by hand. See [TESTS.md](TESTS.md) for the versions really
  tried.
- Debian installed without the Internet has no guest agent, and only the CD as a source of
  packages.

## Between the computer and its VMs

- Shared folders are added while the VM is off. On Linux they need virtiofsd 1.13 or later, and
  a Windows guest takes WinFsp and shows only the first folder. On Windows they need
  spice-webdavd in the guest, and KVM Studio open; they are slower, and keep no link.
- Files travel through the guest agent, slowly. It has to be installed. Links inside a
  fetched folder are left out.
- A GNOME session on Wayland in a guest does not send its copied text to the computer:
  GNOME lets no program see the clipboard. Plasma and others do, with the guest tools.
- The display of a Windows guest does not follow the window by itself.
- A guest that draws its pointer inside its picture shows two: its own, a moment late, and the
  one of the console, which follows the hand. Nothing outside the guest can hide the first. It is
  so with the standard graphics card, with Windows, and with the VMs of an ESXi. A Linux desktop on the
  virtio graphics card leaves a single pointer. Elsewhere, `vm_pointer` set to `"none"` keeps only the
  one of the guest. For Windows, see [the pointer](WINDOWS-GUESTS.md#the-pointer).
- The state of Caps Lock and Num Lock is in the status bar when the guest tells it. Nothing is shown
  otherwise.
- With several people on a console and QEMU older than 11.2, a window in movement can leave
  pieces of itself on the screen. KVM Studio cleans the picture once the movement stops.

## Networks

- No bridged network over Wi-Fi: use NAT there. On Windows, bridged and routed networks need Npcap.
- A VM and its computer do not reach each other through a bridged network.
- On Linux, VLANs need libvirt 11.0 or later (Debian 13, Ubuntu 26.04 and Fedora have it,
  Ubuntu 24.04 has not). On a network with VLANs, a card can only send with its own address: no nested
  hypervisor with bridged VMs, no CARP. They are not available on bridged networks.
- Routed networks need a route on the router of the local network.

## Labs, scripts and plugins

- A lab file describes one disk for each VM, and holds no system: the installation images are
  yours. Not every lab of the library was built from end to end: [TESTS.md](TESTS.md) says
  which ones were.
- Scripts run through the guest agent (its own tools on ESXi). They do not run in the VMs of
  another KVM Studio, nor in containers.
- A plugin has all the rights of your account: only allow those you trust. The servers it
  adds have no console, and power actions only.

## Servers

- Files dropped or pasted go to a server only from the window of KVM Studio, not from a
  browser, and folders are not taken. Proxmox VE takes disc images, disk images and
  container templates only: its API has no place for other files.
- Files and text of a VM need its guest tools, and on ESXi an account of the guest. They are
  not there for containers, nor for the VMs of another KVM Studio.
- Copy Text on ESXi takes a Linux desktop with `wl-clipboard`, `xclip` or `xsel`, or Windows,
  with the session of that account open and not locked. Text only, 1 MB at most.
- ESXi has no tools CD for Linux: they come from the distribution.
- ESXi under the free licence refuses every change.
- vCenter was tried with one host. Moving a VM from a host to another was only tried with a simulator:
  see [SERVERS.md](SERVERS.md#vcenter).
- A Proxmox Datacenter Manager does not hand on everything: see
  [SERVERS.md](SERVERS.md#proxmox-datacenter-manager). It shows a paused VM as running.
- Copying a VM from Proxmox VE takes `root@pam`.
- Without any stop, a running VM moves between the nodes of one Proxmox VE cluster, or the hosts of one
  vCenter, only. Anywhere else it is shut down for its last changes, then started at its new place.
  It takes a Linux computer, `root@pam` with its password on Proxmox VE, and a VM that answers a
  shutdown. Another KVM Studio only takes VMs that are off.
- Snapshots do not go to ESXi: it accepts none from outside. Of several branches, only the current one
  follows. The memory of a snapshot stays behind: going back to one taken while the VM ran starts
  the VM from its disks, as after a power cut. One taken while it was off leaves it off.
- ESXi has no templates: one copied there becomes an ordinary VM. Proxmox VE, vCenter and another
  KVM Studio keep it a template.
- A running VM of ESXi is copied from a temporary snapshot, and its disks are first copied inside
  its datastore: that room has to be free.
- The disk of a VM of Proxmox VE that has snapshots does not change storage: the server refuses.
- Proxmox VE keeps the unfinished disk of a move that was cancelled on the target node. It
  shows as an unused volume there, and is removed in its web interface.
- Locking a VM of Proxmox VE by hand takes `root@pam`. Containers are not locked: the server
  gives no way to unlock them again but its command line.
- Containers are not created, copied nor set up. Groups, custom roles, tokens and other
  realms of Proxmox VE stay in its web interface.
- A copy cut by the end of KVM Studio is taken up from Home, not by itself. A disk on its
  way to ESXi starts again from its beginning. Another KVM Studio keeps what it received
  for 30 minutes.
- A file copy to a VM that is given up leaves its `.part` file in the VM.

## Sharing

- An account kept to some VMs neither creates, clones nor deletes any, and has one role for
  all of them.
- The certificate is self-signed: compare its fingerprint.

## Interface

- Drop-down lists open in the style of KVM Studio when the browser engine is Chromium 135 or
  later. With an older one (Debian 13, Firefox), they work the same but open in its own style.

## Packages

- The installer for Windows is not signed: that takes a certificate. The attestation of
  the build can be checked instead, see [WINDOWS.md](WINDOWS.md#installing).
- An update from Help closes and opens the window of KVM Studio. In a browser, it ends the session:
  the terminal shows a new link.
- The repositories hold the latest release only.
- The Flatpak has no root helper: no port forwarding, no repair of libvirt, no hiding of the
  interfaces from the network applet, no rights given on ISO folders, no update from Help,
  no password kept in the keyring, and nothing on a schedule while it is closed. It has its own settings, apart from
  those of another package.
- Going back to a former version: remove the package, install the older one. The VMs
  are not touched. If the older version refuses `config.toml`, remove the setting it
  names.
