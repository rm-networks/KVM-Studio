# Guides

- [First virtual machine](#first-virtual-machine)
- [Networks of a lab](#networks-of-a-lab)
- [A VM on the local network (bridged)](#a-vm-on-the-local-network-bridged)
- [Importing an OVA, an OVF or a disk](#importing-an-ova-an-ovf-or-a-disk)
- [Connecting to Proxmox VE](#connecting-to-proxmox-ve)
- [Connecting to ESXi](#connecting-to-esxi)
- [Connecting to another KVM Studio](#connecting-to-another-kvm-studio)
- [Copying a VM from one place to another](#copying-a-vm-from-one-place-to-another)
- [Files in and out of a VM](#files-in-and-out-of-a-vm)
- [A folder shared with a VM](#a-folder-shared-with-a-vm)
- [A graphics card, or another PCI device, for a VM](#a-graphics-card-or-another-pci-device-for-a-vm)
- [A USB device for a VM](#a-usb-device-for-a-vm)
- [Snapshots and backups](#snapshots-and-backups)
- [A lab that starts in order](#a-lab-that-starts-in-order)
- [Troubleshooting](#troubleshooting)

## First virtual machine

1. In the first-run assistant, choose where VMs are stored and the folder of
   your ISO images. Both can be changed later in Edit > Preferences.
2. File > New Virtual Machine, Typical. Pick the ISO image: its name is enough
   for KVM Studio to suggest the system.
3. Choose a name and a disk size. The disk file grows as it fills.
4. Start the VM. The console opens in a tab: click in it to type there.
5. Once the system is installed, VM > Install Guest Tools puts a CD in the VM.
   Run it there to get copy and paste, a display that follows the window, and
   file copies.

A Windows 11 VM needs a TPM, which the Linux version provides. See
[WINDOWS.md](WINDOWS.md) for the Windows version.

## A system that installs itself

File > Easy Install, for Windows 11, Windows Server, Ubuntu Server, Debian and Fedora Server. The usual
assistant is still there for everything else.

1. Choose the installation image. KVM Studio says what it found; for Windows, choose the
   edition.
2. Type the name and the password of the account to create, and choose the region. The
   display language of Windows is the one of the image.
3. Install. The installation asks nothing. The VM turns off once at the end, then starts
   ready to use.

For Windows, set the virtio-win image in the Preferences first: the guest tools are then
installed too. Without a product key, Windows is installed but not activated.

Until the end, the password is on a small temporary CD in the tools folder, readable by
your account only. It is deleted when the installation ends. If KVM Studio is closed at
that moment, this happens when it is opened again.

## Networks of a lab

Edit > Virtual Network Editor lists the networks. Two exist from the start:
`kvmnet8` (NAT, the VMs go out through this computer) and `kvmnet1` (host-only,
the VMs and this computer).

A firewall between two segments takes three networks:

1. Keep `kvmnet8` for the outside.
2. Add two host-only networks, for instance `LAN` and `DMZ`. Untick DHCP and the
   host card on both: the firewall will give the addresses.
3. Create the firewall VM with the firewall profile, which has three network
   cards, and plug them into the three networks.
4. Plug the other VMs into `LAN` or `DMZ`.

Diagram shows which VM is on which network. Reservations always
gives the same address to a card. Before a network is
deleted, the editor names the VMs that use it.

## A VM on the local network (bridged)

On Windows, the same window installs [Npcap](WINDOWS.md#bridged-networks) first. In the Virtual Network Editor, Add Bridged asks for a wired card. A VM
plugged into this network gets its address from your router and is reached like
any other computer. The settings of the card do not change.

The VM and this computer do not see each other through that network. Add a second
card to the VM, on `kvmnet1`, when they must. Wi-Fi cards are not offered, because
access points refuse the addresses of VMs.

## Importing an OVA, an OVF or a disk

File > Import takes `.ova` and `.ovf` files, and disks alone: VMDK, VDI, VHD,
VHDX, QCOW2 and raw images. The file is only read.

1. The window shows what was found: system, memory, CPUs, firmware, disks
   and network cards. Change what you need.
2. Choose the network of each card.
3. Read what is listed as left out: a device without an equivalent here is not
   imported.
4. Keep SATA as disk controller for a system that comes from another hypervisor:
   it needs no extra driver. Change to virtio once the drivers are installed.

When the OVA holds checksums, they are compared. An image that refers to another
file of the computer is refused.

An imported system may still need a repair: network settings bound to the former
card, drivers of the former hypervisor, or a Windows activation.

## Connecting to Proxmox VE

1. File > Connect to Server, Proxmox VE. Type the address and the user, for
   instance `root`, and choose the realm. A token is typed whole: `user@realm!token`.
2. Compare the fingerprint with the one in the web interface of the server: node >
   System > Certificates.
3. The VMs appear under the server. Double-click the server for its page: load,
   networks, disc images, access, tasks, log and shell.

## Connecting to ESXi

The same window, ESXi or vCenter. The account of a host is usually `root`. A host with the free
licence can only be looked at.

## Connecting to another KVM Studio

1. On the other computer, Edit > Preferences > Interface: add an account, tick the
   sharing box, restart KVM Studio. Its address and fingerprint are shown
   there.
2. Here, File > Connect to Server, KVM Studio of another computer. Type the
   address, the name and the password of the account, and compare the fingerprint.

## Copying a VM from one place to another

Drag the VM onto a server, onto another computer, or onto My Computer. The same copies
are in the right-click menu, under Manage. A window asks for the name, the storage or
folder, and the network. Several VMs selected with Ctrl+click go together.

On Linux, a VM may be running when it goes between this computer, Proxmox VE and ESXi. It
works during the copy, is shut down for the last changes, and starts at its new place.
Anywhere else, shut it down first.

- It is always a copy: the original stays where it is. Delete it yourself once the
  copy has started properly.
- Snapshots follow when Take its snapshots along is ticked, except to ESXi. The state of the
  TPM does not. A Windows with BitLocker asks for its recovery key, once: have it at hand.
  On an ESXi server the copy has no TPM: the key is asked at each start.
  Without an answer, Windows powers the VM off after a minute. Start it again.
- The network cards get new MAC addresses. A system with a fixed address may need
  its network set again.
- Help > Activity shows the progress, the speed and the time left, and cancels.
- A copy between two servers goes through this computer, which needs the room for
  the largest disk.

- KVM Studio says beforehand when the TPM stays behind, and when the room may be missing here or
  on the server.
- Cut by the network, a copy goes on by itself when it comes back within two minutes, ten when a
  VM is copied while it runs or with its snapshots, so that a server can restart meanwhile. Cut
  by the end of KVM Studio, it is offered again on Home. It goes on from where it was, except a
  disk on its way to ESXi, a VM copied while it runs and one copied with its snapshots: these start
  again, and what they had made is removed first.

## Files in and out of a VM

The VM has to run with the QEMU guest agent, which the guest tools install. VM >
Copy Files sends or fetches several files and folders at once. They are
compared once copied. A file that exists already is only replaced if you say so.

Files travel through the agent, a few megabytes per second at best. For tens of
gigabytes, share a folder.

The VMs of a Proxmox VE or ESXi server have the same Copy Files, and Install Guest Tools for
what it needs. See [SERVERS.md](SERVERS.md#files-and-text-of-a-vm).

## A folder shared with a VM

With the VM off: VM settings > Add > Shared folder. Choose a folder of yours and the name it
has in the VM. The settings then show what to do in the guest. When KVM Studio runs on Windows,
see [WINDOWS.md](WINDOWS.md#shared-folders). On Linux, a Linux guest opens it with:

```bash
sudo mount -t virtiofs docs /mnt
```

In a Windows guest, install the guest tools and [WinFsp](https://winfsp.dev), then type
once in a command prompt opened as administrator:

```bat
sc config VirtioFsSvc start= auto && sc start VirtioFsSvc
```

The folder shows up as a drive, now and at each start. With several folders, Windows only
shows the first one.

The VM writes there with your rights. Tick "Read only" when it should not write.

## A graphics card, or another PCI device, for a VM

On Linux. VT-d or AMD-Vi has to be on in the firmware settings of the computer, and on
some Intel systems `intel_iommu=on` in the options of the kernel.

With the VM off: VM settings > Add > PCI device. Devices listed together go together. Those
this computer uses are greyed out, with the reason. The device leaves this computer when
the VM starts and comes back when it stops.

## A USB device for a VM

With the VM running: VM > Removable Devices, then the device. It leaves this computer and
appears in the VM. The same entry gives it back, and so does stopping the VM. A device this
computer uses, such as a mounted disk or the network card of its connection, is refused with the
reason. On Windows, the menu first installs [UsbDk](WINDOWS.md#usb-devices), the driver it takes.

## Snapshots and backups

A snapshot is a point to come back to. It lives inside the disk of the VM, so it is
lost with that disk. VM > Snapshot Manager takes them, by hand or automatically.
On Debian, Ubuntu and Arch Linux, [a VM with UEFI takes none](LIMITATIONS.md#virtual-machines).

A backup is a whole copy in another folder, best on another disk. VM > Backups sets
the folder, how often, and how many to keep. Verify Backup reads a backup again, whole,
and compares everything in it with the digests made with it: the disks, the UEFI variables
and the TPM. Nothing is restored. Restore makes a new VM and leaves the present one alone. The VM
can run meanwhile. Scheduled backups and automatic snapshots are also made while KVM Studio is closed, as long as your session is
open. On Linux, to have them made even after you log out:
`sudo loginctl enable-linger $USER`.

A backup also holds the UEFI variables and the state of the TPM, where Windows keeps the
key of BitLocker: keep it in a folder that only you can read. Keep the recovery key too: an
older system may not read a TPM made on a newer one. Restore says it beforehand, the VM gets
a new TPM, and Windows asks for the key once. Restore offers the former addresses of the
network cards; if the first VM is still there, take new ones.

## A lab that starts in order

Put the VMs of the lab in a folder of the library. Right-click it, Start Order: the
domain controller first, a pause, then the servers, then the clients. Start the
Machines follows that order, Shut Down the Machines follows it backwards.

## A lab drawn, imported or shared

- **Draw it**: Tools > Network Lab Designer. See
  [Virtual networks](NETWORKING.md#network-lab-designer).
- **Import one**: Tools > Lab Library lists the labs of the project. Choose one, read what it
  holds, give an installation image for each kind of system, then Import. The systems that
  Easy Install knows can install themselves with the account you type. The description of the
  lab says what to do next, often a script to run.
- **Share yours**: Export in the designer, then [labs/README.md](../labs/README.md).

A lab comes with its scripts, and only you run them. Read them first, as anything that comes
from others.

## The same script in several machines

Tools > Scripts keeps your scripts. Choose one, Run, then tick the machines: those of
this computer, of a Proxmox VE server, of an ESXi server. Each answers in its own line, with
its exit code.

- Languages: sh, bash, Python, PowerShell and cmd. Machines whose system cannot run the
  language are not offered.
- The guest agent must run in the machine; on ESXi, the tools of the guest and an account of the guest,
  asked each time and not kept.
- It runs with all rights in the guest, as root or SYSTEM.
- Arguments are given to the script as they are typed. Do not write a password in a script:
  give it as an argument.

## Finding what is wrong

Help > Diagnostics looks at the computer, libvirt, the networks, the disks and the machines,
problems first, each with what to do. It changes nothing.

- **Check the Disks** reads the disks of the machines that are off.
- A Windows that crashed: the cause of its latest blue screens is read from the guest when
  its agent runs. Without it, type the code on the blue screen.
- **Save the Report** writes a file to join to a question. Names and addresses are left out.

## Troubleshooting

| What you see | What to do |
| --- | --- |
| "Permission denied" when a VM starts (Linux) | KVM Studio opens the way through your own folders by itself. If the disk is under a folder of another account, give QEMU the right to go through it: `sudo setfacl -m u:qemu:x <folder>` (`libvirt-qemu` on Debian and Ubuntu). |
| No VM can be created, "not in the libvirt group" | Help > Check This Computer, then Repair. |
| VMs are very slow | Turn on VT-x or AMD-V in the firmware of the computer. On Windows, turn on Windows Hypervisor Platform. |
| No network in the VMs (Linux with Docker) | Docker blocks forwarded traffic. KVM Studio reports it and changes nothing: allow the `kvmnet` bridges in the `DOCKER-USER` chain. |
| Copy and paste does not leave a Linux VM | In a Wayland session, install the guest tools again (VM > Install Guest Tools), then log out and in: they bring what is missing since 1.2.4. GNOME does not allow it: use an X11 session there. |
| A VM has no network, or a network does not work | Edit > Virtual Network Editor > Diagnose checks the cards, DHCP, the gateway and the names, and tries the address and the port you type. |
| "The certificate has changed" | The server was reinstalled or its certificate renewed. If you know of neither, do not go on. |
| A copy to Proxmox VE is refused for want of a storage | Accept the content type Import on a storage: Summary tab of the server. |
| ESXi refuses every change | The host has the free licence. |
| A copy was cut by the end of KVM Studio | Home offers to take it up where it was, or to give it up. To or from a server, connect to it first. |
| Another operation was cut short | What it left behind is removed at the next start, and on a server at the next connection. |

`kvm-studio --check` checks the computer and the configuration. Help > Activity
keeps what was done and what failed.
