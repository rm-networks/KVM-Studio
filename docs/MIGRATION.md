# Coming from VMware Workstation or VirtualBox

KVM Studio reads the files these programs export. The original virtual machine is only
read: keep it until the new one has run for a while.

- [Before you leave](#before-you-leave)
- [From VMware Workstation or Player](#from-vmware-workstation-or-player)
- [From VirtualBox](#from-virtualbox)
- [Import](#import)
- [First start](#first-start)
- [Networks](#networks)
- [What is called how](#what-is-called-how)
- [What does not follow](#what-does-not-follow)

## Before you leave

In each virtual machine, while the former program still runs it:

1. **Remove the snapshots you no longer need.** An export holds the present state only. A
   disk that depends on another file, which is what a snapshot makes, is refused by KVM
   Studio: it would be half a disk.
2. **Write the BitLocker recovery key down**, or suspend BitLocker, in a Windows that uses
   it. The state of the TPM does not travel, and Windows asks for the key at its first start
   elsewhere.
3. **Decrypt the virtual machine** if the program itself encrypted it. An encrypted disk
   cannot be read by anything else.
4. **Remove the tools** (VMware Tools, Guest Additions). Afterwards their uninstaller often
   refuses to run.
5. **Note the fixed addresses.** The network card changes model and place: Windows and some
   Linux systems take it for a new one.
6. **Shut it down fully.** Not suspended, not saved. In Windows, `shutdown /s /t 0` also
   skips the fast startup, which leaves the disk half closed.

## From VMware Workstation or Player

**Workstation**: File > Export to OVF, with a name that ends in `.ova` for a single file.

**Player** has no such menu. Its folder holds a command that does the same:

```bash
ovftool "machine.vmx" "machine.ova"
```

**Disks alone.** A `.vmdk` that is one file is imported as it is. One cut in pieces
(`-s001.vmdk`, `-s002.vmdk`) or in the middle of a snapshot (`-000001.vmdk`) is refused: use the
export.

## From VirtualBox

File > Export Appliance, format OVF 1.0 or 2.0, one `.ova` file. Or in a terminal:

```bash
VBoxManage export "machine" --output machine.ova
```

**Disks alone.** A `.vdi` without snapshots is imported as it is.

## Import

File > Import, then the `.ova`, or the disk. The window shows what was found and lets you
change it:

- **Firmware**: keep what the original had. A system installed with a BIOS does not start
  with UEFI, nor the other way round. For a disk alone, KVM Studio cannot know: if the
  screen stays on "no bootable device", import again with the other one.
- **Disk controller**: keep SATA. Every system knows it. virtio is faster, but an installed
  Windows needs its driver before the change.
- **Network**: choose one for each card, see [below](#networks).

The disks are converted to QCOW2, which keeps snapshots. The import needs the room for that
copy, and says so when there is not enough.

## First start

1. **Install the guest tools**: VM > Install Guest Tools. They bring the copy and paste, the size
   of the screen, the files in and out and the clean shutdown.
2. **Windows** may ask to be activated again: the hardware changed.
3. **Windows that stops on a blue screen at start** (`INACCESSIBLE_BOOT_DEVICE`): the disk
   controller is not SATA, or the firmware is not the former one.
4. **Linux without network**: its configuration names the former card. `ip link` shows the new
   name, to write in Netplan, NetworkManager or `/etc/network/interfaces`.
5. **Linux that stops in an emergency shell**: `/etc/fstab` names disks as `/dev/sda1`. Use their
   UUID, which `blkid` shows.

## Networks

| Before | In KVM Studio |
| --- | --- |
| VMnet8, NAT | `kvmnet8`, NAT |
| VMnet1, Host-only | `kvmnet1`, host-only |
| VMnet0, Bridged; Bridged Adapter | `kvmnet0`, bridged, on a wired card. [On Windows, with Npcap](WINDOWS.md#bridged-networks) |
| LAN segment; Internal Network | A host-only network with DHCP turned off, or an isolated one: Edit > Virtual Network Editor |
| NAT Network | A NAT network of your own |
| Port forwarding | Virtual Network Editor, on a NAT network |
| Reserved addresses in `vmnetdhcp.conf` | Virtual Network Editor, DHCP reservations (Linux) |

The addresses are chosen in the Virtual Network Editor: give a network the subnet of the
former one, and the virtual machines with a fixed address keep it.

## What is called how

| VMware Workstation | VirtualBox | KVM Studio |
| --- | --- | --- |
| Library | List of machines | Library |
| VMware Tools | Guest Additions | Guest tools |
| Suspend | Save State | Suspend (Linux) |
| Snapshot Manager | Snapshots | Snapshot Manager |
| Linked clone, full clone | The same | The same |
| Shared folders | Shared folders | Shared folders (Linux) |
| Removable Devices | Devices > USB | Removable Devices |
| Virtual Network Editor | Network Manager | Virtual Network Editor |
| Ctrl+Alt releases the mouse | Host key (right Ctrl) | Ctrl+Alt |
| Unity | Seamless mode | No equivalent |
| Connect to Server (ESXi) | No equivalent | Connect to Server: ESXi, Proxmox VE |

In Edit > Preferences > Interface, "A click in the console keeps the mouse and the keyboard in
the virtual machine" gives the behaviour of these programs when the guest tools are not
there.

## What does not follow

- Snapshots, the state of the TPM, the UEFI variables: with Secure Boot, KVM Studio starts
  with those of a new machine.
- Shared folders, USB filters, sound, serial and parallel ports: set again, or left out. The
  import lists what it leaves out.
- 3D acceleration: the graphics card of KVM Studio draws in 2D.
- The virtual machines of a VMware or VirtualBox that still runs are not touched. Both can
  stay on the computer. On Linux, VirtualBox and KVM may not run virtual machines at the same
  time.

What was tried for this guide is in [TESTS.md](TESTS.md).
