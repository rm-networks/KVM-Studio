# Tests of 1.2.3

What was tested, how, and what was not. Two kinds of tests are told apart:

- **automatic**: run by the CI at each change, on Fedora 44, Debian 13, Ubuntu 26.04,
  Arch Linux and Windows Server 2025, with real QEMU processes on Windows and libvirt's test driver
  on Linux; the servers are imitated;
- **real**: done by hand or by a script against real systems, before the release.

## Real systems used

| System | Version |
| --- | --- |
| This computer | Fedora 45, QEMU 11.1.3, libvirt 12.6 |
| Proxmox VE | 9.3.1, one node |
| ESXi | 9.0.0, one host |
| Windows 10 | with Npcap 1.90 |
| Two computers with KVM Studio | Debian 13, system libvirt with AppArmor, as VMs of the Proxmox VE server |

## Real tests of 1.2.3

| Test | Result |
| --- | --- |
| Cores and threads of this computer, of Proxmox VE and of ESXi | on this computer and on Proxmox VE, the same as `lscpu`. None of the three has two threads per core: that case is only automatic |
| Page and tooltip of a VM of Proxmox VE and of ESXi | memory, processors and size of the disk are those of the server |
| VM started on Debian 13 with a disk missing, not readable, damaged or in use, too much memory, a stopped network, a missing bridge; memory saved on a full disk | each cause recognised |
| VM of Proxmox VE started while locked | the message of the server is shown, and kept in the activity log |
| Page loaded, then reloaded, during a copy on Proxmox VE | the operation is still followed |
| Pause of a running VM of ESXi | no longer offered |

## Real tests of 1.2.2

| Test | Result |
| --- | --- |
| Copies from and to Proxmox VE and ESXi, network cut for 40 s in the middle | go on, disks identical, nothing left behind |
| Windows on a Xeon 6973P-C, which has AMX | Linux stopped at boot with AMX announced to it; without, it reaches its prompt in 9 seconds |
| Bridged on Windows 10: address asked to a real DHCP server, then 3000 large packets to the gateway and back | address given, 3000 out of 3000 come back; the network of the computer works before, during and after; nothing left running |
| Speed of the same | 10 Mbit/s each way, in a test machine whose own network stack reached 21 Mbit/s one way. Not measured on a real computer |
| Accounts over HTTPS: one that uses, one that only looks | the second sees the console, but its keys do not arrive and every change is refused |
| Shared folder, Debian 13 with AppArmor and Fedora 45 with SELinux | root and an ordinary account of the guest write as the owner; a file of root and a device node are refused |
| Shared folder, read only | every write refused |
| Memory saved and restored while a folder is mounted | the guest goes on writing, open files included |
| PCI: a sound card alone in its group | seen in the VM, given back to its driver at the stop |
| PCI: group with the disk and the network cards of the computer, USB controller with a keyboard | refused |
| USB: storage and keyboard connected to a running VM, then taken back | works |
| USB: mounted storage, network card that is up | refused |
| APT, DNF and pacman repositories added on Debian 13, Fedora 45 and Arch Linux | signatures accepted, package downloaded |
| Arch Linux, in a virtual machine | networks made, a VM with UEFI and TPM runs, snapshot, shared folder |

The PCI and USB devices were those of a virtual machine used as a computer, not real
hardware. No graphics card was given to a VM.

## Real tests of 1.2.0

| Test | Result |
| --- | --- |
| Proxmox VE to ESXi, then ESXi to this computer | disks identical to a direct copy (`qemu-img compare`) |
| ESXi to Proxmox VE | the VM starts, its guest agent answers |
| This computer to ESXi | the VM starts |
| Copy to Proxmox VE, KVM Studio killed on the way | local files removed at the next start, those of the server at the next connection; the second copy succeeds |
| Copy to ESXi killed on the way | the half-made VM is removed at the next connection, the others are untouched |
| Session of a server expired | renewed without asking |
| Copy between two KVM Studio, both ways, network cut for 12 s in the middle | goes on, content identical, nothing left behind, the copies start |
| Use of a VM through another KVM Studio: start, pause, resume, reset, power off | works |
| Other KVM Studio stopped, then started again | taken up without a new login |
| Unknown certificate, wrong guest password, routes closed to guests | refused |
| Guest logged out with a console open, over HTTPS | console closed, session refused afterwards |
| Password kept by GNOME Keyring | used after a restart, found in no file of KVM Studio, erased with the server |
| Backup of a running VM, system libvirt and AppArmor | content identical, check passed, the restored VM starts, the scheduled one ran by itself |
| Backup cancelled | nothing left |
| Snapshot of a running VM: name, return, removal, snapshot lost in a disk | works |
| Address reservations with the real dnsmasq | given, changed, taken back, without restarting the network |
| Proxmox VE: pools, a user, a role, a disabled user | works; the disabled user can no longer log in |
| Proxmox VE: a container | start, terminal, snapshot, return, removal |
| Files and folders with accents and quotes, to a VM and back | identical |
| A VM kept in a closed home folder, Debian 13 | starts |
| Installation of the .deb on a new Debian 13 | works |

## Not tested for real

- A graphics card given to a VM, and a real USB device other than storage.
- A shared folder in a Windows guest.
- Npcap over a real network card.
- Windows 11.
- Clusters of Proxmox VE with several nodes, and versions older than 9.
- ESXi 7 and 8, and a host under the free licence.
- KWallet: only GNOME Keyring was.
- Copies of very large disks (more than a few gigabytes), and a server restarted during
  a copy.
- The delay of the console was not measured again against other software.

## Where each request stands

**There**: worked before 1.2.0. **New** or **better**: done and tested in 1.2.0 or later.
**Partial**: read the last column. **No**: not done.

| Subject | State | What remains |
| --- | --- | --- |
| Separate connectors, one interface | there | |
| Library with servers, state, version | there | servers are not put in folders |
| Reconnection, silent servers | better | |
| Page of a server | better | no graph over time |
| Proxmox VE administration | better | groups, realms and tokens; making containers |
| ESXi administration | better | what its licence refuses |
| Copies between all systems | better | the VM must be off |
| Progress, speed, cancel, digests, room, cleanup | new | |
| Taking up a cut copy | new | not after KVM Studio is closed |
| Import of OVA, OVF and disks | new | |
| Export: OVA, OVF, disks alone | better | |
| Virtual hardware | there | |
| Snapshots: tree, names, sizes, lost, automatic | better | |
| Bridged on Linux | there | no Wi-Fi |
| Bridged on Windows | new | needs Npcap; no Wi-Fi |
| Network editor, reservations | better | VLAN only on servers |
| Network diagram | new | view only |
| Speed of the console | there | not measured again |
| Copy and paste, display that follows, time | there | Wayland guests, Windows display |
| Shared folders | new | Linux computers only |
| Notices that stay closed | there | |
| Files in and out of guests | better | a cut transfer starts again |
| HTTPS sharing apart from web mode | there | |
| Other KVM Studio | better | |
| Sessions listed and ended | new | |
| Accounts and roles for sharing | new | no right for each VM |
| Certificates, login limits, request origin checks | there | |
| Passwords in the keyring | new | |
| Activity log | new | |
| Labs | new | no dependencies beyond the order |
| Backups | new | |
| USB | better | Linux computers only |
| PCI and graphics card | new | Linux computers only; no graphics card tested |
| Signed Windows installer | no | needs a certificate |
| APT, DNF and pacman repositories | new | our own, not COPR nor AUR |
