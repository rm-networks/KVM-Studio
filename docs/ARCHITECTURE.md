# Architecture

KVM Studio drives QEMU/KVM through libvirt. It runs in a native window or in a
browser, and is installed from a .rpm or .deb package.

## Principles

- **libvirt is the source of truth.** No VM state is stored anywhere else.
  KVM Studio's own data goes into the domain `<metadata>`, under the namespace
  `https://github.com/rm-networks/kvm-studio/ns/1.0` (prefix `kvmstudio`).
  After each definition, the XML is read back with `XMLDesc()`, since libvirt
  normalizes it. The library folder of a VM (`folder`) is noted with the
  library root it is relative to (`library`): after the VM location changes,
  a VM under the new root is placed by the real path of its files.
- **virt-manager and virsh compatibility.** Domains, networks and volumes
  created by KVM Studio stay usable in these tools.
- **No hard-coded path.** URI, pools, networks, ports and folders come from the
  configuration, with detected defaults.
- **ISO folders are read-only.** Never a copy, a move or a write in an ISO
  library.
- **Path confinement.** Every path received from the client is resolved and
  must then be under the VM folder or under a declared ISO library, otherwise
  the request is refused (403). The server does the check, with the rules of
  `kvmstudio/rules.py` and `kvmstudio/paths.py`. Two exceptions
  for the owner only, as a file dialog would allow: the existing disk a new
  VM starts from (used where it is, copied or moved in) and the folders the
  Browse buttons list in a web browser (`/api/files`). A guest stays
  confined there too. ISO libraries stay read only: a disk found there can
  only be copied.
- **No shell.** External tools (`qemu-img`, `nft`, `firewall-cmd`, `ufw`,
  `semanage`, `setfacl`) are called with a list of arguments, never through a
  command built as text.

## Backends

The core of KVM Studio (the HTTP API, the library and its rules, the console
relay, the live events) never speaks to the hypervisor itself. It speaks to a
backend, through a common interface:

```
Core            kvmstudio/api, services, auth, console, events, rules.py
  |             (business logic and the HTTP API)
  v
Common layer    kvmstudio/backend: protocol.py, types.py, errors.py,
  |             capabilities.py, events.py, profiles.py, select.py
  v
Linux backend   kvmstudio/backend/linux: libvirt, QEMU/KVM, qemu-img,
                the root helper, polkit, ACLs, firewall, systemd
Windows backend kvmstudio/backend/windows: QEMU processes, driven through QMP
Shared          kvmstudio/backend/common: disk images, OVA, tools CD, plans
```

The Linux backend keeps every rule of this document: libvirt
stays the source of truth, the VMs stay usable in virt-manager and virsh, and
the helper stays the only component running as root.

Dependency rules:

- The core imports the common layer only. No module of the core imports
  libvirt or lxml, builds or reads a libvirt XML, runs qemu-img or virsh,
  calls the helper or names libvirt's folders. `tests/backend/test_architecture.py`
  checks it on every module and fails when a new one does.
- The common layer depends on nothing of the core but the configuration.
  `select.py` is the one place that names the two backends, to open one.
- The Linux backend may use the shared parts of the core (configuration,
  paths, translations, the library and its rules); the core never imports it.
- Nothing that belongs to the hypervisor crosses the line: operations take
  and return plain values (`types.py`), never an XML document or a libvirt
  object.

What a backend provides, as facets of `Backend` (`protocol.py`):

| Facet | What it does |
| --- | --- |
| `host` | the hypervisor connected to, the hardware offered to a new VM, KVM, memory used |
| `vms` | list, records (disks, UEFI variables, KVM Studio's fields, notes), power, rename, undefine, files moved |
| `creation` | new VMs, clones (checked first, then copied by a job the core runs as a task) |
| `hardware`, `disks`, `options`, `usb` | the definition of a VM: CPUs, memory, cards, drives, disks, firmware, boot |
| `snapshots` | list, take, revert, delete |
| `storage` | disk images: format, backing chain, copies |
| `networks` | NAT and host-only networks, port forwarding |
| `isos`, `scan` | access of the hypervisor to ISO images, VMs found in a folder |
| `console`, `display`, `guest_tools` | VNC and serial access points, displays, guest agent and tools CD |
| `events` | VM events (changed, removed, rebooted) and the link to the hypervisor |
| `setup`, `uninstall`, `platform` | installation and environment checks, privileges, firewall, host addresses |

A backend declares what it can do in its `Capabilities`; the core asks
"does this backend handle X?", never "is this Linux?". It fails with the typed
errors of `errors.py` (NotFound, Conflict, Invalid, Denied, Unsupported,
Unavailable, Malformed, TimedOut, Failed). The core turns each kind into its
HTTP status; the stable codes (`libvirt.no_domain`, `vm.bad_name`...) are part
of the HTTP API and do not change with the backend.

The authorization rules stay in the core and apply through the backend: the
owner and the LAN guest, the confinement to the library, the refusal of
another VM's disk and of a backing chain leaving the library. The rules live
in `kvmstudio/rules.py`; the backend calls them at the moment it is about to
open a file, so that nothing outside the library is even opened for a guest.

What is specific to the Linux backend: libvirt and its XML, the root helper
and its polkit rules, the ACLs on ISO folders, the firewall (LAN sharing and
port forwarding), the systemd units, `/dev/kvm` and the `libvirt` group. The
web server's check of the local account of a loopback client reads
`/proc/net/tcp`; elsewhere it falls back on the session token.

What is specific to the Windows backend, which has no libvirt under it:

- KVM Studio is the source of truth: each VM is a JSON file in
  `%LOCALAPPDATA%\kvm-studio\vms`, the networks are in `networks.json`.
- A running VM is a QEMU process that outlives the application, which finds it
  again through its control socket. QMP, the VNC display, the serial port and
  the guest agent are local sockets (AF_UNIX) in the user's own folder; none of
  them listens on TCP.
- QEMU does not lock disk images on Windows. A VM therefore starts only once its
  control socket was tried and nothing answered there.
- A network is a QEMU process without a machine, used as a switch; its user
  mode network gives DHCP, DNS and NAT, and opens the forwarded ports.
- QEMU uses the hypervisor of Windows (`whpx`) when it is active, and emulation
  otherwise.
- The account of a loopback client is found through the table of TCP
  connections of Windows and the owner of the process.

See [BACKENDS.md](BACKENDS.md) to write a backend and validate it.

## Processes

The main process only holds the window (pywebview, Qt WebEngine) or the tray
icon. The backend (Uvicorn, FastAPI, libvirt connection, event loop) runs in a
child process (`shell/backend_process.py`). libvirt is never loaded in the Qt
process: both share the GLib `GMainContext`, which leads to crashes.

The events of the backend reach the frontend through the `/ws/events`
WebSocket.

## Root helper

`kvmstudio-helper` is the only component running as root. It is a systemd
service listening on a Unix socket, exposing only named operations with
validated parameters, each one authorized by polkit:

- opening and closing the web port (firewalld or ufw);
- NAT port forwarding (nftables table `inet kvmstudio`);
- declaring and removing ISO libraries, and access fixes on ISO images
  (SELinux context `virt_content_t` or ACL);
- adding the caller's account to the `libvirt` group;
- removing the package at the end of an uninstall.

There is no generic command execution operation.

How it works:

- systemd creates the socket `/run/kvmstudio-helper.sock` (unit
  `kvmstudio-helper.socket`) and starts the service at the first connection;
- each connection carries one JSON request `{"op": ..., "params": {...}}`,
  read within 2 s; at most 16 connections are served at once, 8 per account;
- only the syntax of the parameters is checked before polkit: any extra key,
  unexpected type, relative path or unknown operation is refused there.
  Paths, VMs, networks and accounts are only looked at once polkit said yes,
  so a caller without the right gets the same answer whatever it names; they
  are checked again just before the change;
- the caller is identified by the kernel (`SO_PEERCRED`: pid, real uid) and
  never by a field of the request; polkit (`pkcheck`) authorizes this process
  for the action of the operation, showing the desktop authentication window
  when needed;
- paths are resolved (symbolic links and `..` included), and must then be
  strictly under a declared library: those of `/etc/kvm-studio/helper.toml`
  and those users declared from Preferences, which the helper keeps in its
  state file `/var/lib/kvm-studio/helper-state.json` (root only);
- the file is then reopened component by component with `O_NOFOLLOW` from the
  library root, and the tool receives `/proc/self/fd/N`: replacing a folder
  with a symbolic link between the check and the change therefore has no
  effect.

| Operation | polkit action | Effect |
| --- | --- | --- |
| `iso_acl` | `org.kvmstudio.helper.iso-acl` | ACL `u:<qemu>:x` on the library folders down to the image, `u:<qemu>:r` on the image; for a library a user declared, `u:<qemu>:x` also on the folders right above it that belong to that user |
| `add_iso_library` | `org.kvmstudio.helper.iso-library` | declares a folder: resolved, existing, a folder, owned by the caller, neither a system folder (`/`, `/etc`, `/usr`, `/var`, `/boot`, `/root`, `/proc`, `/sys`, `/dev`, `/run`, `/bin`, `/sbin`, `/lib`), inside one, nor above one; administrator password on every call |
| `remove_iso_library` | `org.kvmstudio.helper.iso-library` | forgets a library of the caller's and takes back the ACL entries the helper added for it; administrator password on every call |
| `clear_iso_libraries` | `org.kvmstudio.helper.iso-library` | at uninstall: forgets every declared library, taking back every entry the helper added when asked to |
| `list_iso_libraries` | none | the libraries of helper.toml and the caller's; changes nothing |
| `join_libvirt` | `org.kvmstudio.helper.join-libvirt` | starts the libvirt service when nothing listens, adds the caller to the `libvirt` group and gives their UID the ACL `rw` on its sockets until they are made again, for the session already open; no parameter, refused for root and UIDs below 1000, administrator password on every call |
| `clone_vm_state` | `org.kvmstudio.helper.clone-state` | copies the UEFI variables and the TPM state of a powered off VM to its clone; takes the two UUIDs only and reads both files from libvirt (`qemu:///system`); both VMs shut off, checked before and after the password; the copy goes to a new file in a folder of the caller's under `KVM-Studio/VM/`, with the owner and mode of the original (QEMU for the NVRAM, swtpm's account for the TPM); links, hard links and existing files are refused; administrator password on every call |
| `set_port_forwards` | `org.kvmstudio.helper.port-forward` | NAT port forwarding of one network: takes the network name and the rules (protocol tcp or udp, host address, host port, VM address, VM port, description); checks the ports (1 to 65535), the addresses, and that the VM address is in the network's subnet read from libvirt (`qemu:///system`); writes the nftables table `inet kvmstudio` again as a whole (`nft -f`), and `route_localnet` on the bridge for loopback rules; administrator password on every call |
| `list_port_forwards` | none | the rules kept by the helper; changes nothing; root and members of the `libvirt` group only (groups read from the kernel, `SO_PEERGROUPS`) |
| `lan_port` | `org.kvmstudio.helper.lan-port` | opens the HTTPS port of LAN sharing in firewalld (`kvm-studio` service, runtime only) or ufw, and writes down what it opened; administrator password on every call |
| `close_lan_port` | `org.kvmstudio.helper.lan-port-close` | closes what `lan_port` wrote down and nothing else; no parameter; no password in the active session, refused elsewhere |
| `upgrade_package` | `org.kvmstudio.helper.upgrade-package` | upgrades the `kvm-studio` package in a transient systemd unit, only from the repository the administrator added (`/etc/apt/sources.list.d/kvm-studio.sources` or `/etc/yum.repos.d/kvm-studio.repo`); no parameter, administrator password on every call |
| `remove_package` | `org.kvmstudio.helper.remove-package` | removes the `kvm-studio` package in a transient systemd unit; no parameter, administrator password on every call |

Every ACL bit the helper adds is written to its state with the inode it was
added on. Removing a library takes back only those bits, never an entry that was
there before (an entry the helper only completed gets its former value back),
and the search permission on a folder above several libraries stays while one
of them needs it. A file replaced since keeps whatever it has. Folders of other
accounts above a library are never changed: the ISO picker shows the command to
run. The NetworkManager rule is only carried by a package file. A VM
kept under the home folder is reached the same way: when it starts, the backend
gives QEMU's account the right to go through the folders above its disks that
belong to the user (`setfacl u:qemu:x`), without the helper and without the right
to list them.

A plain package removal runs `kvmstudio-helper --clear-state`, which takes back
the entries still recorded, then deletes `/var/lib/kvm-studio`.

Every action that opens or grants something asks the administrator password
on every call, with one exception kept on purpose: `iso-acl` is
`auth_admin_keep`, so making several images of a library readable in a row
asks it once; for five minutes the same
process may then give QEMU read access to other images of the declared
libraries, nothing else. The LAN sharing port is opened at runtime only: a
crash, a reboot or a firewall reload leaves it closed. At boot
(`kvmstudio-forwards.service`) and when the backend starts without sharing, a
port still recorded as open is closed.

The units that run the helper's code as root (`kvmstudio-helper.service`,
`kvmstudio-forwards.service`, `kvmstudio-bridge@.service`) are confined by
systemd: no new privileges, no device nodes, no namespaces, no SUID files, no
realtime scheduling, `@system-service` system calls only, `UMask=0077`, at
most 64 tasks for the helper. `ProtectHome` cannot be used: ISO libraries may
sit in home folders.

## Interface modes

The two modes are exclusive and chosen in the configuration (applied on
restart).

| Mode | Listens on | Access |
| --- | --- | --- |
| Window | 127.0.0.1, random port | token per session |
| Local web | 127.0.0.1:60080 | token required, link printed at start |
| Shared web (`share_on_lan = true`) | LAN, self-signed HTTPS on 60443 | guest account with a password, otherwise refuses to start |

### Accounts

Accounts are made in Preferences > Interface and kept in `accounts.json`, each with a
name, a role and the argon2 hash of its password. An unknown name takes as long to
refuse as a wrong password. Changing or removing an account ends its sessions. The
single password of versions before 1.2.2 (`guest.hash`) is read as the account `guest`,
which is also who signs in without a name. Login attempts are limited (`login_max_attempts`). A session ends after 30 minutes without activity and
after 24 hours in any case; its consoles close with it (code 4401). The owner lists
the sessions and ends one.

Three roles: `owner` (window mode session or login from 127.0.0.1), `guest` and
`viewer`. The backend checks the rights on every route.

A viewer is a guest limited to what reads: any other method than GET answers 403.
In their graphical console the server drops keys, mouse, clipboard and resize requests,
and closes the connection on a message it does not know; in the serial console it
drops what is typed.

An account may be kept to some VMs (`vms` in `accounts.json`). The rule is then the other
way round: only the routes in the allow-list of `auth/roles.py` answer, each with the UUID
of one of its VMs, and the lists, tasks and events are filtered. A route added later is
refused until someone puts it there.

- Allowed to the guest: creating, deleting, changing, starting and stopping
  VMs, console, snapshots, clones, picking ISO images from the libraries and
  existing `kvmnet` networks (a card on any other network answers 403).
- Forbidden to the guest (403 on every route, `auth/roles.py`, tested by direct
  calls): Preferences and ISO libraries (`/api/preferences`), the network
  editor (`/api/networks/...`, only the list stays), LAN sharing
  (`/api/sharing`), the access fix of an ISO (`/api/isos/access/fix`), first
  run, uninstall, restart and closing actions (`/api/setup`, `/api/uninstall`,
  `/api/restart`, `/api/session`), importing a VM's disks from outside the
  root (`/api/vms/{uuid}/import`), the host's USB devices and their
  connection to a VM (`/api/usb`, `/api/vms/{uuid}/usb`; a device the owner
  connected stays usable in the guest system), opening a library folder in
  the host's file manager (`/api/library/folders/open`). PCI devices and shared
  folders (`/api/pci`, `/api/vms/{uuid}/passthrough`) are refused too. There is no raw
  XML editor, and every path stays confined.

The owner's token is only accepted from a loopback address; a guest's session
cookie (HttpOnly, Secure, SameSite=Strict) only on the HTTPS listener. Both
listeners run in the backend process, on one event loop. The loopback one only
answers to `127.0.0.1` and `localhost` as host name (DNS rebinding).

Other accounts of the same computer reach the loopback address too. Every
loopback connection is checked against the account that runs the backend:
the kernel lists the owner of each TCP socket in `/proc/net/tcp` and
`/proc/net/tcp6`, and a client of another account gets 403, token or not. When
the client's socket is not listed (another network namespace, no `/proc`), the
token alone is checked and a warning is logged. The token itself never reaches
a command line: the window gets it inside its own process, and a browser is
opened (or the tray icon copies a link) with a single-use code valid a few
seconds, which the page trades for the token at once (`/api/auth/redeem`).

Both listeners bound what a client can make the backend hold: 64 KiB of
request body before signing in and 8 MiB after (`413` beyond, counted as
it arrives), 128 requests and connections at once, 32 WebSockets per guest
session or address, three password checks at a time (argon2id takes 64 MiB
each), and login attempts counted before the password is checked. A
WebSocket whose `Origin` is not the page's own address is refused. Every
answer carries a Content Security Policy (scripts from the application only,
no framing), `X-Content-Type-Options`, `Referrer-Policy` and, on HTTPS,
`Strict-Transport-Security`; the API schema is only served by the
development server. The HTTPS listener accepts TLS 1.2 or later, with
ECDHE AEAD suites only.

Turning sharing on or off opens or closes the port through the helper. The
shared console uses `<graphics type='vnc' sharePolicy='allow-exclusive'>`:
several noVNC clients can connect and the interface shows how many people are
connected (event `console.viewers`). Each client has its own VNC connection
through libvirt. From two people on, the guest keeps its resolution: the relay
reads the client to server RFB stream message by message and drops
SetDesktopSize (owner and guests alike), the interface stops asking and greys
out View > Autofit Guest, and each client scales the picture to its window.
With one person left, Autofit Guest applies that person's window size again.
Besides keeping each picture steady, this avoids a QEMU VNC server defect seen
with QEMU 11.1: when one client resizes the guest while another is connected,
the other client can miss parts of the following updates with the compressing
encodings (Tight, ZRLE), leaving stale areas until they change again. Raw
updates and resolution changes made by the guest itself are not affected.

## Guest integration

- **Copy and paste (text only).** Every VM with a display gets
  `<channel type='qemu-vdagent'>` with `<clipboard copypaste='yes'/>`, unless
  Options > Isolation turns it off. The host clipboard is linked to noVNC by the
  pywebview API in window mode and by `navigator.clipboard` in web mode (secure
  context: 127.0.0.1 or HTTPS). Text pasted from the host reaches QEMU
  NUL-terminated, as the VNC extended clipboard asks; the console relay removes
  that NUL, which QEMU would otherwise hand to the guest. See
  [Copy and paste](#copy-and-paste) for what the guest side needs.
- **Guest tools installation.** KVM Studio builds with `xorriso` a small
  `KS_TOOLS` CD in `<location>/KVM-Studio/Tools` and inserts it in one drive of
  the VM. For Windows the CD also carries `virtio-win-guest-tools.exe`, copied
  from the virtio-win ISO of the Preferences, which is only read. The user starts
  the installation inside the VM: `Install-Tools.bat` on Windows, `install.sh`
  on Linux. Nothing is typed for them, so the keyboard layout does not matter.
  qemu-guest-agent then confirms that the agent answers, and ejecting puts back
  what the drives held before.
- **Easy install.** `services/install_media.py` reads which system an image holds, and
  in which editions: the label of the volume for Ubuntu, the description inside
  `install.wim` for Windows, on UDF. `services/answers.py` writes the answers
  (`autounattend.xml`, `autoinstall` for Ubuntu, a preseed for Debian, a kickstart for
  Fedora) and `services/easy_install.py` puts
  them on a small CD of their own; the source image is only read. Windows finds the file
  by itself, after a few presses of Enter for its "press any key". Ubuntu only skips its
  question when the kernel is started with `autoinstall`, so the first start uses the
  kernel of the image directly, without changing the definition of the VM. Debian and
  Fedora start the same way: the preseed is added to a copy of the initrd, the kickstart is
  on a CD named `OEMDRV`, which the installer looks for.
  The installer powers the VM off when it is done. The CDs are then taken out, the
  answers deleted and the VM started. What says that an installation is under way is
  the CD file itself, `install-<uuid>.iso` in the tools folder: nothing is lost when
  KVM Studio closes in between. The CD holds the password (hashed for Ubuntu, readable
  for Windows, which takes nothing else): it is readable by this account and QEMU only.

## Copy and paste

The chain is: guest application, guest clipboard, `spice-vdagent` in the guest
session, the virtio port `com.redhat.spice.0`, QEMU's `qemu-vdagent`, the VNC
extended clipboard, the console relay, noVNC, then the host clipboard (Qt in
window mode, the browser in web mode). Host to guest works as soon as the agent
runs. Guest to host depends on the agent seeing the copy:

| Guest session | Host to guest | Guest to host |
|---|---|---|
| Linux, X11 (Plasma X11, GNOME on Xorg, Xfce...) | Yes | Yes |
| Linux, Wayland, Plasma and the compositors with a data control protocol | Yes | Yes, with the guest tools of 1.2.4 |
| Linux, Wayland, GNOME | Yes | No: only text copied from an X11 (XWayland) application |
| Windows, with the guest tools | Yes | Yes |

Why Wayland differs: `spice-vdagent` (0.22 in Debian 13) is an X11 client, and
the compositor does not serve the Wayland clipboard to an X11 client with no
focused window. Measured on Debian 13 with Plasma 6 on Wayland, a copy made by
a Wayland application: the compositor does take ownership of the X11 selection,
so the agent announces the copy and the host console receives the announcement
(extended clipboard Notify); but when the host asks for the text, the X11
selection serves no text target (`xclip -o` answers `target STRING not
available`), so nothing arrives. After that first failure the guest stops
announcing for the rest of the session: a second copy produces nothing at all.
The same test in a Plasma X11 session delivers the text, accents included.

The guest tools therefore bring an agent of our own, `kvm-studio-clipboard`, started
with the session. In a Wayland session it takes the place of `spice-vdagent`: it speaks
the same protocol with the `spice-vdagentd` service, and reads and writes the clipboard
with `wl-paste` and `wl-copy`. That takes a compositor that lets a program without a
window see the clipboard (`ext-data-control` or `wlr-data-control`): Plasma, Sway,
Hyprland and others do, GNOME does not. There, and in an X11 session, the agent ends at
once and `spice-vdagent` works as before. Under GNOME, use an X11 application for the
copy.

The Linux guest tools install `spice-vdagent` and `qemu-guest-agent`; the
agent starts with the next graphical session. On Windows, the virtio-win guest
tools installer (`virtio-win-guest-tools.exe`, on the `KS_TOOLS` CD) installs
the SPICE agent service along with the drivers and the QEMU guest agent.

In a shared console the VM has one clipboard: a copy in the guest is offered to
every session on the console (owner and LAN guests), and text pasted by any of
them replaces it.

Line ends: noVNC sends CRLF line ends, as the VNC extended clipboard defines,
and QEMU passes them on to the guest as they are.

### Checking copy and paste in a Windows guest

1. The VM was made by KVM Studio, or Settings > Options > Isolation shows copy
   and paste allowed; `virsh dumpxml <vm>` lists
   `<channel type='qemu-vdagent'>` with `<clipboard copypaste='yes'/>`.
2. VM > Install Guest Tools, then run `Install-Tools.bat` from the `KS_TOOLS`
   CD inside Windows; sign out and in again.
3. In Windows, `services.msc` shows "Spice Agent" running (vdservice), and
   Task Manager shows `vdagent.exe` in the session.
4. Host to guest: copy `Grüße, été 2026` on the host, click in the console,
   paste in Notepad: the text appears with no extra character at the end.
5. Guest to host: copy a line in Notepad, paste on the host (text editor):
   same text. Repeat with two lines.
6. Repeat 4 and 5 in window mode and in web mode (Firefox and a Chromium-based
   browser). If 5 fails only in a browser, check that the console had the
   focus when copying.

## Disks

NVMe controllers (hidden when the installed libvirt lacks it), SATA,
virtio-scsi, IDE and virtio-blk. qcow2 or raw creation with optional
preallocation. Existing qcow2, raw, VMDK, VDI or VHDX disks, with a conversion
offered. Normal, independent persistent (`snapshot='no'`) and independent non
persistent (`<transient/>`) modes. Utilities: expand, compact, convert,
information.

The format of an existing disk is never read from its content: a raw disk is
written freely by its VM. It is the format declared in the libvirt definition
of the VM that uses the file, otherwise the one its name stands for (`.qcow2`
for qcow2, raw for anything else), and it is always passed to `qemu-img` with
`-f`. A qcow2 disk brought in without a base gets an empty `<backingStore/>`;
one with a base keeps it, and the chain is logged. A guest may only use disks
whose whole chain lies in the library, and never the disk of another VM.

A disk added to a running VM is attached live first (`virDomainAttachDeviceFlags`)
and written to the config only once QEMU took it; a disk removed from a
running VM is detached, and the config and the file change only once the
guest has released it. New q35 VMs get 14 `pcie-root-port` controllers so
that hotplugged devices find a slot.

## USB devices

`backend/linux/usb.py` reads `/sys`: USB devices except hubs, the block devices below
them, their mount points (`/proc/self/mountinfo`), swap (`/proc/swaps`), device mapper
holders, and the network cards that are up. What the host uses is refused. A
device is attached live as `<hostdev type='usb' managed='yes'>` by bus and
device number; libvirt sets the owner and SELinux label of the device node,
so the helper is not involved.

On Windows, no program takes a device from its driver. QEMU does it through UsbDk, a driver
the person installs: `backend/windows/usbdk.py` lists what UsbDk sees with its
`UsbDkHelper.dll` (loaded from `System32` only), and asks Windows for the names, the
drives and the network cards behind each device. The drives are locked and dismounted while
QEMU takes the device, and the VM keeps it by bus, address and identifiers. A device
unplugged meanwhile is taken out of the VM, so that what is plugged in its place stays with
the computer.

## PCI devices

`backend/linux/pci.py` lists the IOMMU groups. A group is given whole, in the definition
of a VM that is off, as `<hostdev type='pci' managed='yes'>`: libvirt takes the devices
from their drivers at the start and gives them back at the stop. A group is refused
when it holds the boot screen, a network card that is up, a disk in use, a USB
controller with a keyboard or a mouse, or a part of the computer itself. Clones do not
keep PCI devices.

## Shared folders

A shared folder is a libvirt `<filesystem>` with the virtiofs driver. libvirt starts
virtiofsd as root, so the definition names `/usr/bin/kvm-studio-virtiofsd` instead: it
becomes the owner of the folder, without any capability and without a way back, then
starts virtiofsd. Whoever writes in the guest writes as that person, a file of root
stays closed, and no device node can be made. The folder has to belong to the person;
the whole home folder, the VM library, and a folder that contains either are refused. An
ISO library is shared read only.

QEMU has no virtiofs on Windows. A folder goes there through a virtio serial port of the VM,
named as SPICE names it (`org.spice-space.webdav.0`): spice-webdavd listens on 127.0.0.1:9843 in
the guest and sends each connection cut into frames. `backend/windows/folders.py` puts the connections back together and
`backend/common/webdav.py` answers them, a WebDAV server with nothing but the shared folders. Every
path is resolved, links and junctions included, and refused when it leaves its folder; the names Windows
gives a meaning to (`CON`, `file:stream`) are not files. A file is written beside the one it
replaces, which stays whole when the copy is cut. The same folders are refused as on Linux.

When the guest leaves the channel, maybe in the middle of a frame, KVM Studio leaves its connection too and
makes a new one. Two things of Windows matter there: `shutdown` does not wake a thread that reads, so the
socket is really closed (`local_socket.leave`), and QEMU did not see that the other end had left before
it read the socket again, when the guest was already talking (`qemu-socket-hangup.patch`).

## Snapshots with the memory on Windows

QEMU refuses them under the hypervisor of Windows (WHPX), for two reasons
`packaging/windows/qemu/qemu-whpx-snapshot.patch` answers. WHPX does not track the memory a
running guest writes: the VM is stopped first, and QEMU still refuses when it is not. And QEMU
does not read all the state of a virtual processor: the patch adds the memory types, the
debug and Hyper-V registers, the interrupt controller as the hypervisor gives it, the
message pages, the timers, the clock of the partition, and the state of a hypervisor loaded in the
guest, which Linux does at its start. A guest is refused while virtual machines run inside it.

A memory only goes back to a VM that has every device where it was. A VM whose devices came or
went while it ran therefore keeps, in its snapshot, the definition it was started with and the
slot of what was added (`Machine.started`, `Machine.slots`). The files next to the disks (TPM,
variables of Secure Boot) are copied while the VM is stopped.

The suspension of a VM when KVM Studio closes is such a snapshot, under a name nobody can give
(`.suspended`), kept in `Machine.suspended`. The next start loads it and deletes it before the VM
goes on, since its disks change from there. Until then, whatever would write to these disks is refused.

## Networks on Windows

The switch of a network is a QEMU without a machine: a hub whose ports are the VMs, the user mode
network (libslirp) and, when there is one, the process that reaches a card of the computer. Our QEMU adds
two things to it, in `packaging/windows/qemu`:

- `qemu-hub-vlans.patch`: a port of the hub takes a list of VLANs, with the rules of a bridge
  of Linux. One VLAN goes without its tag, several go with it, none only passes what has no tag.
- `slirp-dhcp.patch`: the DHCP server of libslirp reads a file (`KVMSTUDIO_DHCP`) at each
  request: whether it answers, the end of the range, the gateway it announces and the reservations. A
  change applies without touching the VMs.

`backend/windows/router.py` is the gateway of a routed network, in a process of its own. It answers ARP for
the gateway, passes the IPv4 packets on between the switch and the card of the default route, opened
with Npcap, and finds the MAC addresses on both sides. It only passes packets whose source is in the subnet of the
network, and it learns an address only from an answer to its own question. What is meant for this computer goes
through the router of the local network, since a frame sent by Npcap never comes back to Windows.

`backend/windows/drivers.py` downloads the installers of Npcap and UsbDk from their own sites, only opens
them when their SHA-256 is the one written there, and leaves the rest to the person.

## Bridged networks on Windows

`backend/windows/wire.py` runs in a process of its own next to the switch of the
network, and carries frames between it and a card opened with Npcap. It hides from the
VMs what is meant for the computer, refuses frames with the address of the computer, and
ends with the switch. Npcap is loaded from `System32\Npcap` only.

## Proxmox VE servers

`pve/` is a client of Proxmox VE's own API and does not go through the backend
layer: it is not another hypervisor of this computer. It only uses the backend
for the local half of a copy.

- `client.py`: HTTPS with the standard library, one connection per call. A
  certificate is trusted when a system authority signed it, or when it is
  exactly the one the user accepted (it is then the only trusted one). The
  ticket is renewed every hour; the password stays in memory until the server
  is disconnected or KVM Studio closes.
- `servers.py`: `$XDG_CONFIG_HOME/kvm-studio/servers.json`, mode 0600, without
  any secret.
- `console.py`: relays noVNC to the server's `vncwebsocket`. The page only gets
  a single-use key and the password of that VNC session, never the ticket.
- `transfer.py`: to a server, each disk is flattened to a temporary qcow2 in
  the library, uploaded and imported (`import-from`). From a server, `ssh.py`
  runs `qemu-nbd --read-only` there on a private socket forwarded by OpenSSH,
  and `qemu-img convert` reads it. The OpenSSH of Windows forwards no such socket: the disk is
  then on a port of 127.0.0.1, which only opens to a TLS key made for that copy. The export ends with the connection. The
  password goes to ssh through `SSH_ASKPASS` and the environment of that
  process, never on a command line; the host key is checked against the one
  the user accepted, in a known_hosts file made for the occasion.

- `node.py`, `hardware.py`, `snapshots.py`: the server itself and the devices of
  its VMs. A change carries the digest of the configuration it was decided on.
- `guest_files.py`: files of a guest through the agent of the server. Reads go
  1 MiB at a time, the size after which the server cuts its base64 answer.

- `access.py`: pools, users and permissions. It never changes root nor the account
  signed in, which could lock everyone out.
- A container is a VM whose path is `/lxc/` in the API. What only makes sense for a
  VM refuses it.

A copy between two servers reads one like a copy from a server, and sends each
disk to the other without defining a VM here.

## Copies

Every copy has two halves that ignore each other. A `Source` (`services/copies.py`)
describes a VM and writes its disks one by one; a destination asks for them. This
computer, Proxmox VE, ESXi and another KVM Studio each provide one or both, so any
source goes to any destination.

- A disk that comes from elsewhere goes through `common/foreign.py` before QEMU
  opens it: format read from the content, no backing file, no reference to
  another file.
- What an operation makes, here or on a server, is written down in a small locked
  file (`services/unfinished.py`). One found unlocked at the next start belongs to
  an operation that was cut. A copy between machines, or of a file to a VM, keeps what
  it needs to go on: it is offered again on Home, and goes on from the last piece both
  sides have. Anything else is cleaned up; on a server, at the next connection. That goes for a VM
  half made too, known by the identifier it was given and by its notes, for a temporary snapshot,
  and for SSH turned on for the copy.
- ESXi refuses a disk in several pieces, so a disk sent there is one file. When its
  sending is cut, that disk starts again; the disks already sent are kept.
- A VM that runs, or that takes its snapshots along, goes through `services/follow.py`. The source
  gives states, the oldest first: each snapshot, then the present. Only what changed since the state
  before is read, over NBD or SSH, and is laid at the destination in the same order. For a running VM,
  the last state is read once it is off. The source is never changed, but for a temporary snapshot.
  What was written since the last flush is kept in memory (64 MiB) and written again after a cut: a
  server whose power fails loses what it had not put on its disk. A disk served over SSH stops being
  so when nothing is heard for 30 seconds, since a cut network is not told to the server.
- Between two KVM Studio, one side only answers requests (`services/handover.py`,
  `/api/handover`), so that a computer behind a firewall can still copy both ways.
  Disks travel as qcow2 in pieces with their place, which is how a cut copy goes
  on, and with a SHA-256 digest. A copy nobody asks about for 30 minutes is
  dropped. The routes are open to guests, held to the same limits as the creation
  of a VM.

## Work without a window

Backups and automatic snapshots follow `services/scheduled.py`. While KVM Studio is open
it does them itself. Closed, the system starts `kvm-studio --scheduled` every fifteen
minutes: a systemd user timer on Linux, a scheduled task on Windows. It does what is due
and ends. A lock file makes sure that only one of the two works; opening KVM Studio stops
the other between two operations. The timer is turned on with the first schedule and
turned off with the last. It only exists for an installed package.

## Backups

`services/backups.py` writes an OVA and a small JSON note beside it. On Linux,
`backend/linux/live_copy.py` asks libvirt for a push backup of a running VM
(`virDomainBackupBegin`), which gives the disks at one instant; on Windows, QEMU is asked
for the same through QMP. The schedule is in
the metadata of the VM, so it follows it. Restoring is an ordinary import.

The descriptor has a section of our own, marked as not required so that other software
passes over it: profile, TPM, addresses of the cards. The UEFI variables and the state of
the TPM are two more files of the archive. On Linux only root reads the originals, so
libvirt reads and writes them, through a storage pool that lasts for the operation
(`backend/linux/hidden_files.py`). They are written to a VM that never ran, never over
those of another.

## Labs

A lab is a folder of the library, its networks and the start order of its machines.
`services/lab_map.py` gathers them for the designer, `lab_check.py` says what does not hold
together, both from what libvirt answers at that moment. The places of the boxes are the only
thing kept (`lab-layout.json`, with the state of KVM Studio).

`lab_file.py` defines the JSON file of a lab. It is read as an input from a stranger: each
field has a type and a limit, networks and machines are written as the same requests as those
of the interface and go through the same checks, no path is read from it, and the images are
chosen by the person in their ISO libraries. `lab_import.py` creates the networks, then the
machines, and removes what it made when one step fails. The scripts of the lab are only added
to the library of scripts.

`lab_catalogue.py` reads `labs/index.json` and one lab at a time from the repository of the
project on GitHub, over HTTPS, when the window is opened, and nothing before.

## Scripts

`services/scripts.py` keeps the scripts and runs them through the channel each platform has:
the QEMU guest agent (this computer, and Proxmox VE through its API) or the tools of the guest (ESXi).
The script is written to a new private folder of the guest, started from it with its output in
a file, read piece by piece while it runs, then the folder is removed. Arguments are a list,
never pasted in a command line. Stopping it ends the processes it started.

## Plugins

See [PLUGINS.md](PLUGINS.md). `services/plugins.py` loads the code of a plugin the owner
allowed, whose files have the digest they had then. A plugin receives a small object of its
own; the routes that reach it check their inputs first.

The windows of a plugin are pages it brings, in a sandboxed frame. `plugin_pages.py` serves the
files that lie beside the page, under a random path given to the interface when the window opens
and forgotten when the plugin is turned off. The page has an origin of its own: it cannot read
the interface, its token or its storage. `kvmstudio.js` exchanges messages with
`PluginWindow.tsx`, which calls the API for it, for this plugin and this window alone.

## When something fails

- Files of settings go through `private_files.py`: written beside, flushed to the disk, then
  put in place. Disks and archives are flushed before they take their name, and before a
  source is removed or a piece is marked as received.
- The loops that watch events, schedules, memory and installations log an error and go on.
- A task always ends in a state, with the cause by its name when it is known: full disk,
  hypervisor away.
- `services/tasks.py` knows which VMs a task reads. Deleting, moving or putting one of them
  back answers 409 `vm.busy`; scheduled work passes over it until the next time.

## Passwords of servers

`services/keyring.py` calls `secret-tool` on Linux, with the password on its
standard input, and the Credential Manager on Windows. The key is the identifier
of the server in our list, tied to its address, port and user: the password kept
for one server is never sent to another.

## ESXi servers

`esxi/` speaks the web services API of ESXi (SOAP) with the standard library.
Its routes, `/api/esxi`, answer with the same shapes as those of Proxmox VE, so
the interface uses the same pages and hides what ESXi does not do. Certificates
are accepted the same way; `esxi.json` holds no secret. An answer with a
document type is refused, so no XML entity is ever expanded. Disks are read and
sent under an HTTPS lease that has to be renewed; a lease that ends early removes
the VM it was making. The console is the
server's own WebSocket (`webmks` ticket), which speaks RFB.

A vCenter speaks the same API with other names. `esxi/vcenter.py` is an `EsxiClient` for one of its
hosts, which turns the fixed names of an ESXi server into the objects of that host as calls leave:
nothing else in `esxi/` knows about it. Consoles and disks come from the host itself, whose
certificate has to be the one the vCenter tells.

`pve/pdm.py` does the same for a Proxmox Datacenter Manager: a `PveClient` for each of its servers,
which turns the paths of Proxmox VE into its own. A path it does not hand on is refused before it
is sent.

## Another KVM Studio

`peers/` signs in to the HTTPS sharing of another computer with one of
its accounts, and relays an allow-list of routes and the two console WebSockets
under `/api/peers/{id}/api/`. Copies are in `peers/transfer.py`. The other computer applies the rights of its
guest account: nothing more is possible from here than from a browser.

Every route and console of these three is refused to a guest of LAN sharing.

## Files of the guests

`services/guest_files.py` copies a file through the QEMU guest agent, in pieces
of 48 KiB: larger ones make some agents hang. An existing file is never
replaced without being asked, in the guest or here. Folders are listed in the guest, then
fetched file by file; a name that would leave the chosen folder is refused.

The same service works for the VMs of Proxmox VE, through the agent calls of its API, and of ESXi,
through its guest operations (`esxi/guest.py`): `ToolsGuest` offers the same methods as the
agent. ESXi takes one operation at a time in a VM, so a busy one is waited for. The
account of the guest comes with each request and is written nowhere, the activity log included.

`esxi/guest_text.py` reads and sets the clipboard with a small command in the session of that
account: `wl-copy` or `xclip` on Linux, PowerShell on Windows. The text goes through a
temporary file that only the account reads, not through the command line.

`pve/guest_tools.py` and `esxi/guest_tools.py` bring the tools to these VMs.

## Source tree

```
kvm-studio/
├── backend/kvmstudio/
│   ├── __main__.py, cli.py  # command line: run, --check, --mode, --uninstall
│   ├── config.py
│   ├── i18n.py, locale/     # messages of the command line and tray icon
│   ├── app.py               # FastAPI and static frontend
│   ├── shell/               # window (pywebview), web mode (TLS, guest)
│   ├── auth/                # owner/guest roles, sessions, rate limiting
│   ├── api/                 # vms, isos, disks, networks, snapshots, console, prefs, tasks
│   ├── services/            # library and its folders, deletion plans, tasks, VM view
│   ├── rules.py, paths.py   # path confinement and the rules of the LAN guest
│   ├── console/             # VNC and serial WebSocket relays
│   ├── events.py            # live events to /ws/events
│   ├── pve/                 # Proxmox VE servers (see above)
│   ├── esxi/                # ESXi servers
│   ├── peers/               # KVM Studio of other computers
│   ├── isolib/              # ISO scan of the libraries
│   ├── guesttools/files/    # contents of the guest tools CDs
│   └── backend/             # the common layer (see Backends)
│       └── linux/           # libvirt, XML builders, qemu-img, helper client
├── helper/kvmstudio_helper/
│   ├── server.py            # Unix socket, named operations
│   ├── paths.py             # resolution, confinement, race-free opening
│   ├── polkit.py            # caller identity, pkcheck
│   ├── state.py, acl.py     # declared libraries, record of the ACL entries added
│   └── ops/                 # iso_acl, iso_library, join_libvirt, clone_state, port_forward, remove_package, upgrade_package (then firewall_port)
├── frontend/src/
│   ├── app/                 # menus, toolbar, library, tabs, status bar
│   ├── features/            # one folder per screen or dialog
│   ├── components/
│   ├── api/                 # typed client generated from the OpenAPI
│   └── i18n/
├── frontend/e2e/            # interface tests (Playwright, test:///default)
├── labs/                    # lab library, read by the application from GitHub
├── packaging/               # nfpm, scripts, systemd, polkit, NetworkManager, firewalld, .desktop, flatpak
└── tests/                   # backend (characterization, contract), helper
```

## Stack

| Layer | Choice |
| --- | --- |
| Backend | Python 3.11+, FastAPI, Uvicorn, Pydantic v2 |
| Hypervisor | `libvirt-python` from the distribution |
| XML | `lxml`, builders per OS profile |
| OS detection | internal profiles, and the libosinfo id recorded by virt-manager |
| Frontend | React 18, strict TypeScript, Vite, Radix UI, Breeze icons, i18next (en, fr) |
| Window | pywebview (Qt WebEngine) |
| Console | noVNC, `qemu-vdagent` chardev, xterm.js for the serial console |
| Answer files | Jinja2 |
| Configuration | TOML validated by Pydantic |
| Packages | nfpm (.rpm, .deb) |
| Quality | ruff, mypy --strict, pytest, eslint, prettier, vitest, Playwright |

The automated tests run on the libvirt `test:///default` driver: neither KVM
nor root is needed in the CI. The helper is tested with simulated commands.
The core also runs on an in-memory backend (`tests/backend/fake_backend.py`),
and the characterization tests (`tests/backend/characterization`) freeze the
HTTP answers and every change sent to libvirt, with its XML.

## Package repositories

`packaging/repository.sh` builds the APT, DNF and pacman repositories in the release job
of the CI, which signs them with a key kept as a secret of the repository. They are
deployed to GitHub Pages and hold the latest release. The .rpm is signed as well.

## Installation

The package installs `/opt/kvm-studio`, the `.desktop` launcher, the
`kvmstudio-helper` service, the polkit rules, the NetworkManager file and the
firewalld service. Python dependencies missing from the repositories are
bundled in `/opt/kvm-studio/vendor`. Flatpak and Snap are not offered: their
sandbox does not fit system libvirt, the helper and polkit.

### Uninstall

The "Uninstall KVM Studio" entry runs `kvm-studio --uninstall-wizard`, a window
showing only the uninstall assistant; `kvm-studio --uninstall` asks the same
questions in a terminal.

1. The backend computes a plan (`GET /api/uninstall/plan`): VMs whose files are
   in `KVM-Studio/VM`, exact files to delete and files kept with their reason,
   `kvmnet` networks and the VMs using them, ISO libraries declared through
   the helper with the number of access rights it added, settings files.
2. The execution (`POST /api/uninstall`) receives the fingerprint of the plan
   shown and refuses it when anything changed in between. The rules are those
   of deleting a VM; a network still used by a kept VM stays.
3. The package is removed by the `remove_package` helper operation, which runs
   `dnf remove` (or `apt-get remove`, or `pacman -R`) in a transient systemd unit
   `kvm-studio-removal`: removing the package stops the helper itself.

A plain `dnf remove` only removes the package files and prints a line pointing
to the "Uninstall KVM Studio" entry.

The first-run assistant goes through: welcome and license, checks (VT-x/AMD-V,
KVM module, nested, libvirt service), joining the `libvirt` group, VM and ISO
locations, interface mode, creating `kvmnet1` and `kvmnet8`. It can be started
again from the Help menu.

## Out of scope

Containers, multiple hosts, clusters, a hypervisor of its own, exposure on the
Internet, macOS hosts, copy and paste of files or images.
