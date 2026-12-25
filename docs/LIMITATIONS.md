# Limitations

What KVM Studio 1.2.6 does not do, or only in part. The differences of the Windows
version are in [WINDOWS.md](WINDOWS.md#what-differs-from-linux).

## Virtual machines

- A copy, an import or a backup leaves the state of the TPM behind. A Windows with
  BitLocker asks for its recovery key.
- A backup leaves the UEFI variables behind. A Windows 11 VM comes back with the
  Windows 10 profile, because the OVF format has no name for it: choose the system
  again in the restore window.
- With KVM Studio closed, scheduled backups and automatic snapshots take an open session
  (or `loginctl enable-linger` on Linux) and an installed package. They start up to fifteen
  minutes late.
- Snapshots are inside the qcow2 disk: none on raw disks, none on a VM whose disks
  back linked clones.
- With a QEMU older than 10.1 (Debian 13), a running VM that has copy and paste takes no
  snapshot, automatic ones included, and is not suspended: QEMU refuses.
- On Windows, neither USB nor PCI devices of the computer are passed to a VM.
- A PCI device needs an IOMMU (VT-d, AMD-Vi). Devices the processor does not isolate
  from each other go together, and a group this computer uses is refused. The graphics
  card of the main screen is never given.
- KVM Studio does not hide from a graphics driver that it runs in a VM.
- When this computer is itself a VM, Windows 11 and Windows Server 2025 can freeze in it:
  see [WINDOWS-GUESTS.md](WINDOWS-GUESTS.md#when-this-computer-is-itself-a-virtual-machine).
- Easy Install covers Windows 11, Windows 10, Windows Server and Ubuntu Server 22.04 or
  later, in 64 bits. See [TESTS.md](TESTS.md) for the versions really tried. Other systems
  are installed by hand.

## Between the computer and its VMs

- Shared folders exist on Linux only, need virtiofsd 1.13 or later, and are added while
  the VM is off. A Windows guest takes WinFsp and shows only the first folder.
- Files travel through the guest agent, slowly. It has to be installed.
- A GNOME session on Wayland in a guest does not send its copied text to the computer:
  GNOME lets no program see the clipboard. Plasma and others do, with the guest tools.
- The display of a Windows guest does not follow the window by itself.
- With several people on a console and QEMU older than 11.2, a window in movement can leave
  pieces of itself on the screen. KVM Studio cleans the picture once the movement stops.

## Networks

- No bridged network over Wi-Fi. On Windows, bridged networks need Npcap.
- A VM and its computer do not reach each other through a bridged network.
- The diagram shows the networks, it does not change them.

## Servers

- ESXi under the free licence refuses every change. vCenter is not supported.
- Copying a VM from Proxmox VE takes `root@pam` and a Linux computer.
- No live migration, and no copy of a running VM.
- Containers are not created, copied nor set up. Groups, custom roles, tokens and other
  realms of Proxmox VE stay in its web interface.
- A copy cut by the end of KVM Studio is taken up from Home, not by itself. A disk on its
  way to ESXi starts again from its beginning. Another KVM Studio keeps what it received
  for 30 minutes.
- A file copy to a VM that is given up leaves its `.part` file in the VM.

## Sharing

- An account uses all the VMs, or looks at all of them. No right for each VM.
- The certificate is self-signed: compare its fingerprint.

## Packages

- The installer for Windows is not signed: that takes a certificate. The attestation of
  the build can be checked instead, see [WINDOWS.md](WINDOWS.md#installing).
- The repositories hold the latest release only.
- Going back to a former version: remove the package, install the older one. The VMs
  are not touched. If the older version refuses `config.toml`, remove the setting it
  names.
