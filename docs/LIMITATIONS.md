# Limitations

What KVM Studio 1.2.2 does not do, or only in part. The differences of the Windows
version are in [WINDOWS.md](WINDOWS.md#what-differs-from-linux).

## Virtual machines

- A copy, an import or a backup leaves the state of the TPM behind. A Windows with
  BitLocker asks for its recovery key.
- A backup leaves the UEFI variables behind. A Windows 11 VM comes back with the
  Windows 10 profile, because the OVF format has no name for it: choose the system
  again in the restore window.
- Scheduled backups and automatic snapshots only happen while KVM Studio is open.
- Snapshots are inside the qcow2 disk: none on raw disks, none on a VM whose disks
  back linked clones.
- On Windows, neither USB nor PCI devices of the computer are passed to a VM.
- A PCI device needs an IOMMU (VT-d, AMD-Vi). Devices the processor does not isolate
  from each other go together, and a group this computer uses is refused. The graphics
  card of the main screen is never given.
- KVM Studio does not hide from a graphics driver that it runs in a VM.
- No Easy Install: the system is installed by hand.

## Between the computer and its VMs

- Shared folders exist on Linux only, need virtiofsd 1.13 or later, and are added while
  the VM is off. In a Windows guest they take WinFsp, which was not tested.
- Files travel through the guest agent, slowly. It has to be installed.
- A Wayland session in a guest does not send its copied text to the computer.
- The display of a Windows guest does not follow the window by itself.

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
- A copy goes on by itself after a cut of the network, not after KVM Studio is closed.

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
