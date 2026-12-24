# Tests of 1.2.0

What was tested, how, and what was not. Two kinds of tests are told apart:

- **automatic**: run by the CI at each change, on Fedora 44, Debian 13, Ubuntu 26.04 and
  Windows Server 2025, with real QEMU processes on Windows and libvirt's test driver
  on Linux; the servers are imitated;
- **real**: done by hand or by a script against real systems, before the release.

## Real systems used

| System | Version |
| --- | --- |
| This computer | Fedora 45, QEMU 11.1.3, libvirt 12.6 |
| Proxmox VE | 9.3.1, one node |
| ESXi | 9.0.0, one host |
| Two computers with KVM Studio | Debian 13, system libvirt with AppArmor, as VMs of the Proxmox VE server |

## Real tests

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

- The Windows version on a desktop Windows 10 or 11: 1.2.0 was only run by the CI,
  on Windows Server 2025, installation and removal included. 1.1.8 was tested on a
  Windows 10.
- Clusters of Proxmox VE with several nodes, and versions older than 9.
- ESXi 7 and 8, and a host under the free licence.
- KWallet: only GNOME Keyring was.
- Copies of very large disks (more than a few gigabytes), and a server restarted during
  a copy.
- The delay of the console was not measured again against other software.

## Where each request stands

**There**: worked before 1.2.0. **New** or **better**: done and tested in 1.2.0.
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
| Taking up a cut copy | partial | only between two KVM Studio |
| Import of OVA, OVF and disks | new | |
| Export | partial | OVA only, no OVF nor disk alone |
| Virtual hardware | there | |
| Snapshots: tree, names, sizes, lost, automatic | better | |
| Bridged on Linux | there | no Wi-Fi |
| Bridged on Windows | no | needs a signed driver, see [WINDOWS.md](WINDOWS.md#why-no-bridged-network) |
| Network editor, reservations | better | VLAN only on servers |
| Network diagram | new | view only |
| Speed of the console | there | not measured again |
| Copy and paste, display that follows, time | there | Wayland guests, Windows display |
| Shared folders | no | see [LIMITATIONS.md](LIMITATIONS.md) |
| Notices that stay closed | there | |
| Files in and out of guests | better | a cut transfer starts again |
| HTTPS sharing apart from web mode | there | |
| Other KVM Studio | better | |
| Sessions listed and ended | new | |
| Accounts and roles for sharing | no | studied, planned |
| Certificates, login limits, request origin checks | there | |
| Passwords in the keyring | new | |
| Activity log | new | |
| Labs | new | no dependencies beyond the order |
| Backups | new | on Windows, VM off |
| USB | partial | storage devices only |
| PCI and graphics card | no | |
| Signed Windows installer | no | needs a certificate |
| APT, COPR, AUR | no | |
