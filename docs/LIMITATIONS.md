# Limitations

What KVM Studio 1.2.0 does not do, or only in part. The differences of the Windows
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
- Only USB storage devices are passed to a VM. No PCI or graphics card.
- No Easy Install: the system is installed by hand.

## Between the computer and its VMs

- No shared folder. virtiofs was studied for 1.2.0 and put off: under the system
  libvirt its service runs as root on the folder it shares, which takes more care
  than this version allowed. Use Copy Files, or a network share.
- Files travel through the guest agent, slowly. It has to be installed.
- A Wayland session in a guest does not send its copied text to the computer.
- The display of a Windows guest does not follow the window by itself.

## Networks

- No bridged network on Windows, nor over Wi-Fi.
- A VM and its computer do not reach each other through a bridged network.
- The diagram shows the networks, it does not change them.

## Servers

- ESXi under the free licence refuses every change. vCenter is not supported.
- Copying a VM from Proxmox VE takes `root@pam` and a Linux computer.
- No live migration, and no copy of a running VM.
- Containers are not created, copied nor set up. Groups, custom roles, tokens and other
  realms of Proxmox VE stay in its web interface.
- A copy cut by the network goes on by itself between two KVM Studio. Towards a
  server it starts again from the beginning.

## Sharing

- One guest account for everybody, with the same rights. No reader, no right for each
  VM.
- The certificate is self-signed: compare its fingerprint.

## Packages

- The installer for Windows is not signed.
- No APT, COPR or AUR repository: updates are downloaded from the releases page.
- Going back to a former version: remove the package, install the older one. The VMs
  are not touched. If the older version refuses `config.toml`, remove the setting it
  names.
