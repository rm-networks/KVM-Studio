# Servers and other computers

File > Connect to Server adds three kinds of machines to the library, next to
this computer. Each has its own connector and shows only what it can do. A
[vCenter](#vcenter) and a [Proxmox Datacenter Manager](#proxmox-datacenter-manager) bring
the servers they manage.

| | Proxmox VE | ESXi | Another KVM Studio |
| --- | --- | --- | --- |
| Tested with | 9.3.1 | 9.0.0 | 1.2.0 |
| Sign-in | user and password (with a TOTP code if any), or API token | user and password | an account of that computer |
| Power, pause, reset | yes | yes | yes |
| Console | yes | yes | yes |
| New VMs, settings | yes | yes, with a paid licence | yes |
| Snapshots | yes | yes, with a paid licence | yes |
| Copy a VM from it | yes, as `root@pam` | yes | yes |
| Copy a VM to it | yes (8.4 or later) | yes, with a paid licence | yes |
| Networks | bridges, bonds, VLAN | port groups, isolated switches | list only |
| Files | send (disc and disk images, container templates), download by address, delete | send any file, delete | its ISO libraries |
| Tasks and log | tasks, system journal | tasks, events | no |
| Shell | yes | yes, from Linux | no |
| Storages and what they hold | yes | yes | no |
| Pools, users, permissions | yes | users and permissions | no |
| Backups, backup jobs | yes | no | no |
| Move a running VM from or to it | yes, from Linux, as `root@pam` | yes, from Linux | no |
| Templates | yes | no: one copied there becomes a VM | yes |
| Files of a running VM | yes, with the guest agent | yes, with its guest tools | no |
| Text to and from a running VM | copy and paste in the console | VM > Copy Text | copy and paste in the console |
| Installing the guest tools | a CD sent to the server | the CD of the server for Windows, a command for Linux | from that computer |

A server goes by its address, or by the display name given when connecting or with
Rename in its menu. Drag a server above or below another one to change their order. The Tasks tab shows what runs on it, with its progress.

## Sending files

Drop files on the tab of a server or on its name in the library, or copy them in the file
manager and paste them there (Ctrl+V). The Files tab has a button too. A dialog lists the
files and asks for the storage; each one is then a task that can be cancelled.

- Proxmox VE sorts them by kind: ISO and IMG, disk images (OVA, QCOW2, RAW, VMDK) and
  container templates (TAR). A storage takes a kind only when its content types say so on
  the server.
- ESXi takes any file, in the `ISO` folder of the datastore. Letters its file system refuses
  become `_`.
- A file of the same name is never replaced. A cancelled file leaves nothing on the server.
- Delete in that tab only reaches disc images and what was sent: never the disk of a VM.

## Files and text of a VM

VM > Copy Files works for the running VMs of Proxmox VE and ESXi as it does for those of
this computer: files and folders, both ways, compared once copied. Files can be dropped on
the tab of the VM too. Nothing goes through a shared folder or a network of the VM: only
through the server you are signed in to.

| | Proxmox VE | ESXi |
| --- | --- | --- |
| In the guest | QEMU guest agent | open-vm-tools on Linux, the tools of the server on Windows |
| Acts as | the system of the guest | the account of the guest you type |
| Text | in the console, with `spice-vdagent` in the guest | VM > Copy Text |

VM > Install Guest Tools brings what is missing:

- **Proxmox VE.** The CD of KVM Studio is sent to a storage that takes ISO images and put in a
  CD drive of the VM, an empty one or a new one. The agent option of the VM is turned on: when
  it was off, or when a drive had to be added, the VM has to be shut down and started once.
- **ESXi, Windows guest.** The server puts its own CD in: run `setup.exe` from it.
- **ESXi, Linux guest.** The window gives the command that installs `open-vm-tools-desktop`,
  `wl-clipboard` and `xclip` from the distribution.

ESXi asks for an account of the guest at each operation. KVM Studio keeps its name and password
in memory until it closes, and writes them nowhere. For Copy Text, this account must have
its session open on the screen. ESXi locks a Windows session when the last console on it
closes: leave the console open meanwhile. The console of ESXi carries no text by itself,
which is why there is a window for it. One text holds 1 MB at most.

## Signing in

For Proxmox VE, type the user and choose the realm in the list: Linux PAM (`pam`) or Proxmox
VE (`pve`). For another realm, or a token, type the whole name: `user@realm` or
`user@realm!token`. Servers saved by an older version are kept as they are.

The certificate of a server is checked before the password leaves this
computer. When no known authority signed it, KVM Studio shows its SHA-256
fingerprint: compare it with the one the server shows. The certificate you
accept is remembered, and a different one later is announced as a change.

The password stays in memory until you disconnect or close KVM Studio. Tick
"Remember the password" to give it to the keyring of the system: the Secret
Service of the session on Linux (GNOME Keyring, KWallet), the Credential Manager
on Windows. KVM Studio writes it in none of its own files. The box only shows
when there is a keyring; on Linux it takes `secret-tool` (package `libsecret` on
Fedora, `libsecret-tools` on Debian and Ubuntu). Forgetting the server erases
the password too.

### Password managers

- **In a browser** (web mode and LAN sharing), the login page and the sign-in windows name
  their fields the way browsers expect. KeePassXC-Browser recognises and fills them.
- **In the window of KVM Studio**, there is no browser extension. KeePassXC can be the Secret Service of the
  session (its settings, Secret Service Integration): "Remember the password" then stores in
  its database. Its Auto-Type works too: the fields are in the order user, password.

A connection that drops is taken up again by itself, session included. While a
server does not answer, its last known VMs stay in the library, greyed out.

## Proxmox VE

- **An account with fewer rights.** An API token does everything but copying a VM
  from the server. The user name is then `user@realm!token` and the password is
  the secret of the token. What its roles do not allow is refused by the server,
  and its answer is shown.
- **Copying from the server.** Proxmox VE has no API to download a disk. KVM
  Studio reads it over SSH, which takes a connection as `root@pam` with its
  password. The SSH key of the server is confirmed like its certificate.
- **Copying to the server.** A storage has to accept the content type Import.
  The Summary tab offers to turn it on.
- **Access.** Pools, users of the `pve` realm and roles given to users. Neither
  root nor the account you are signed in with can be changed from there. Groups,
  custom roles, tokens and other realms stay in the web interface.
- **Tags** show as dots in the library, in the colours set in the options of the
  datacenter, with their names on the page of the VM. They are changed on the server.
- **A padlock** marks a VM held by a task: clone, backup, snapshot, migration...
- **Locking by hand.** Manage > Lock keeps a VM from being started, stopped, changed or deleted by
  anyone, in the web interface too. The server has no lock meant for people: KVM Studio sets
  the one of a backup. Manage > Unlock takes any lock off. After a confirmation only, because a
  task may still be holding the VM. Both take `root@pam`.
- **Storage** tab: each storage with its use, and what takes the room in it, the largest first:
  disks, images, backups, with the VM they belong to. A click on a storage in Summary
  leads there.
- **Cloning.** A full clone takes a number, a storage and a pool, or leaves them to the
  server. A linked clone stays on the storage of its template.
- **Containers** are listed with a cube: power, terminal, snapshots, removal.
  They are created and set up in the web interface of the server.
- Clusters: each node is chosen at the top of the server's tab. Manage > Move to Another
  Node takes a VM to another one. A running VM keeps running; its local disks are copied,
  to the storage you choose. The server is asked first what prevents it, such as a CD or a
  device of the node.
- **Backups** tab: the backups of each storage, restored as a new VM or in place of the one they
  come from, and the backup jobs of the datacenter. Those of containers are listed only.
- **Moving a disk.** In the settings of a VM, a disk goes to another storage, with the VM on or
  off. The server refuses it for a VM that has snapshots.
- **Sending an image.** The API of Proxmox VE first keeps what it receives on the system disk of the
  server. Signed in as `root@pam` with its password, KVM Studio sends the file over SSH to its
  storage instead. Otherwise it refuses a file that has no room on that disk.

## ESXi

- A host under the free licence refuses every change made through its API. KVM
  Studio can then only show it. This is a limit of the product, not of the
  account.
- VMs that are off are copied over HTTPS with the checksum of each disk. A copy
  cut by the network goes on from where it was, except the disk on its way to ESXi, which
  starts again. The host then makes its own disk of the one it received, which takes as long as its
  storage is slow: the copy stays on "Creating the virtual machine" meanwhile.
- The network the host itself is managed through is never offered for a change.
- **Shell**, and a VM moved with its snapshots or while it runs, go through SSH. When it is off on the
  host, KVM Studio turns it on for that time, then off again. The key of the host is compared with
  the one it tells over HTTPS.
- **Access.** Local users, and roles given to them. Neither root nor the account you are signed in with
  can be changed from there.

## vCenter

File > Connect to Server, ESXi or vCenter. The user is written whole, for instance
`administrator@vsphere.local`. Each host is chosen at the top of the tab of the server, and has the
pages of an ESXi server. Manage > Move to Another Node takes a VM to another host, running or not.

Since 1.3.7 this is tried on a real vCenter 9.0 with one ESXi host. Moves between hosts were only tried
with a simulator. Only standard networks are shown, users stay in its own page, there is no shell, and a
running VM does not arrive through vCenter: connect to the host for that.

An ESXi host gets a new certificate when it joins a vCenter. Connected to directly, it then asks you
to check its certificate again.

## In the library

A vCenter and a Proxmox Datacenter Manager are rows that fold up: their servers are under them, and
the VMs under each server. What is folded stays so at the next start. A search opens every level and
keeps the servers where it finds something, by their name or by that of a VM.

- When the manager does not answer, or before you sign in to it, the servers it had last stay in
  sight, greyed. A click on one signs in to the manager.
- A server you also connected to directly says how each of its rows reaches it: "direct", or
  "through" the manager. They are recognised by their address, so a server given by its name in
  one place and by its IP address in the other is not.

## Proxmox Datacenter Manager

Its Proxmox VE servers appear in the library under it, with what the manager hands on:
VMs, power, suspension to disk, console, options, snapshots, tasks, load and shell. The rest takes a connection to the
server itself: disks and network cards of a VM, new VMs, images, networks, access, backups, and
copies from and to this computer. Its Proxmox Backup Server are not shown.

Sign in to that server as well (Sign In to Its Server for the Rest, in the menu of a VM or of the server)
and its VMs under the manager get the full menu and the full settings of Proxmox VE: KVM Studio goes to the
server for them. It has to be the same address in both places, and the same VM, number and name.

Move to Another Server hands a VM from one of its servers to another. The manager has to be allowed
to do it by both.

## Another KVM Studio

On the other computer, make an account in Preferences > Interface and turn on
sharing. Here, sign in with that name and password (`guest` for a KVM Studio older than
1.2.2). Its VMs do what this account may do there: use and
change VMs, not the settings of that computer, its networks or its files.

A click on the computer in the library shows how busy it is, like the page of a server:
CPU, memory, system disk, room left for its VMs and its ISO images, version and
uptime. Any account may see it, and it gives no path, user or program of that computer.
A KVM Studio older than 1.2.5 does not tell, and the page says so.

VMs are copied both ways when both sides run 1.2.0 or later. Each disk is sent
with its SHA-256 digest, and a copy interrupted by the network goes on from where
it was for a minute and a half before it gives up.

On the shared computer, Preferences > Interface lists who is logged in and logs
someone out, consoles included. A session ends after 30 minutes without activity
and after 24 hours in any case.
