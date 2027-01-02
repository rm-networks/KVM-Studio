# Changelog

## 1.3.8 (2027-01-02)

Copies and backups that can be cut at any moment without leaving anything behind, and that say
beforehand what will be missing.

New:

- Verify Backup reads a whole backup again and compares it with what was written, without restoring
  it. It says what to do when it is damaged.
- Before a copy, an export or a backup, KVM Studio says when the room is missing, with what is needed
  and what is free, when the TPM stays behind, and when to keep the BitLocker recovery key.
- Entering a VM shows its Caps Lock and Num Lock in the status bar, here, on Proxmox VE and on ESXi.
  Nothing is shown when the VM does not tell them.

Better:

- A copy to Proxmox VE whose storage has no room to hold the disks on their way writes them straight
  in those of the VM, instead of failing halfway.
- When a copy fails because the other end is lost, the message says that it can be taken up again
  from Home.
- While an ESXi server copies or converts a disk, which takes an hour for a large one, KVM Studio
  shows how far it is instead of staying at the same point.

Fixed:

- A backup of a VM with a TPM, restored on a computer whose system is older (from Fedora to Debian 13 for
  instance), made a VM that did not start, without saying why. The restore window now says that the
  older system cannot read this TPM, and the VM gets a new one: a BitLocker disk asks for its recovery
  key. Nothing was lost: a VM restored before can be restored again.
- KVM Studio killed during the copy of a running VM, or of a VM with snapshots, left a half-made VM
  and its disks, a temporary snapshot or SSH turned on on ESXi, and Resume failed. All is undone at
  the next start, or at the next connection to the server, and the copy can be started again.
- KVM Studio killed during the backup of a running VM: the backup went on inside QEMU, filled the
  disk with a hidden file, and the next one was refused. It is stopped at the next start.
- The backup of a running VM whose guest agent was slow to answer showed no progress, and could wait
  for ever. On Windows, such a VM could stay with its file systems frozen.
- A copy to Proxmox VE or ESXi checked the room of the server halfway only. It does before anything
  is copied. And it asked for twice the room needed when the disks go through SSH, which refused copies
  that fit.
- The copy of a running VM from a busy Proxmox VE server failed when a part of the disk took more
  than a minute to be read. It goes on.
- The copy of a running VM waits up to ten minutes for a server that restarts, then goes on. Before, it
  stopped there, or waited for ever for an ESXi server whose SSH was off again after its restart.
- A connection that broke after a quiet moment of more than two minutes, in the copy of a large disk,
  was not tried again and the copy stopped. It is.
- A Proxmox VE or ESXi server that lost its power during the copy of a running VM, and was back at
  once, could be missing what it had received last and not yet written. It is sent again.
- A Proxmox VE server kept a disk in use after the network was cut during a copy, which then could not
  go on.
- A Proxmox VE or ESXi server too busy to answer for two minutes while it made the disks of a copy, or a
  Proxmox VE server that answered "Broken pipe" then: the copy was said to have failed, and the VM was
  there. It is waited for ten minutes.
- A copy failed when a busy Proxmox VE server took more than twenty seconds to start making the VM: what
  had been sent was deleted while the server read it.
- A copy to a busy ESXi server could fail after twenty seconds, before anything was copied.
- A copy, an export or a backup stopped by a full disk says so.
- On a computer whose disk was very busy, KVM Studio gave up starting after ten seconds.

## 1.3.7 (2026-12-31)

A console that answers sooner, closing that never cuts a VM in silence, and more on the VMs that
already exist.

New:

- A serial port can be given to a VM that exists, or taken back: Settings > Options > General. It
  takes effect at its next start.
- On Linux, the graphics card of a VM is chosen among all those QEMU has: virtio, standard, VGA, QXL,
  SVGA II, Cirrus, or none for a VM that shows its picture on a card of its own.
- Plugins can ask what a VM is made of, on this computer, Proxmox VE and ESXi: addresses and masks,
  gateways, DNS servers, interfaces, disks and system. What is unknown is told apart from what is
  empty. See [docs/PLUGINS.md](docs/PLUGINS.md#what-a-virtual-machine-is-made-of).
- A VM of a Proxmox Datacenter Manager can be suspended to disk. Once you are signed in to its
  server too, its menu and its settings offer all that Proxmox VE does: disks, network cards, clones,
  backups, files. Its menu offers to sign in there.

Better:

- In the console, the picture follows the keyboard and the mouse sooner, here and on Proxmox VE:
  88 ms from the key to the picture before, 35 ms now. ESXi, at 26 ms, did not need it.
- vCenter was tried on a real one, 9.0, and not only on a simulator.

Fixed:

- When KVM Studio closed and suspended the VMs, it waited 15 seconds only, then offered to power off
  those still being written, as its first choice. It waits for the end, says which VM cannot be
  suspended and why, and leaves it running unless you choose otherwise.
- The snapshot buttons of the toolbar were greyed out on the VMs of Proxmox VE, ESXi and the
  managers. They work there as on a VM of this computer.
- Copies of VMs to a vCenter failed: "A specified parameter was not correct: dcPath".
- A vCenter without any connected host showed an empty page. It says so.

## 1.3.6 (2026-12-30)

Plugins get windows of their own, and every window can be resized.

New:

- A plugin can add windows that show its own pages: any HTML, CSS and JavaScript, opened from the
  Tools menu, a menu of its own, a button, or the menu of a VM or a server. The guide and an example,
  a notebook for the VMs, are in [docs/PLUGINS.md](docs/PLUGINS.md).
- Windows are resized by their edges and corners. Their lists and panels follow.
- On Windows, Help > Check This Computer says whether Npcap, which bridged and routed networks
  need, is there and works, and installs it.

Better:

- Scroll bars are thin, rounded and in the colours of the theme, everywhere.

Fixed:

- The Task Manager of Windows showed KVM Studio as "Python". It shows its name and its icon. On
  Linux, the lists of processes show `kvm-studio` and `kvmstudio-helper`.

## 1.3.5 (2026-12-29)

Copies between systems keep what they should, and the library shows who manages what.

Better:

- In the library, a vCenter or a Proxmox Datacenter Manager folds up, with its servers under it and
  their VMs under each server. What is folded stays so the next time.
- A server also added directly says so, and the same one under its manager says what it goes through.
- When a manager does not answer, its servers stay in the library, greyed.
- Before a copy, and before going back to a snapshot, KVM Studio says when the memory of a snapshot
  is not copied and the VM will start afresh.
- The README says how to install right under the demo.

Fixed:

- After the copy of a VM, going back to a snapshot taken while it was running left it off. It now
  starts, without its memory. A snapshot taken with the VM off leaves it off.
- A template copied to this computer, to Proxmox VE, to another KVM Studio or to a vCenter arrived as
  a VM. It stays a template. An ESXi server alone has none: this is said before the copy.

## 1.3.4 (2026-12-29)

A fix of the Flatpak. The other packages were not affected.

Fixed:

- In the Flatpak, exports to OVA, OVF, VMDK, VDI and VHDX and the backups failed with "Unknown file
  format 'vmdk'", since 1.2.8, its first version. So did the import of these files and of VHD ones,
  and the copies from and to ESXi. No backup was made there: start one once updated (#2).
- In the Flatpak, a running VM or its snapshots could not be moved to another system, since 1.3.3:
  "qemu-nbd is not installed".

## 1.3.3 (2026-12-29)

Running VMs and their snapshots move between Proxmox VE, ESXi and this computer, several VMs are
handled at once, and vCenter and Proxmox Datacenter Manager join the servers.

New:

- A running VM moves between this computer, Proxmox VE and ESXi (from KVM Studio on Linux). Its disks
  are copied while it works, then it is shut down, the last changes follow, and it starts at its new
  place. The original stays, powered off.
- Snapshots move with the VM, except to ESXi, which accepts none.
- Several VMs are selected with Ctrl+click: power, move, copy, backup, delete.
- Proxmox VE: backups of the storages listed, made, restored and deleted; backup jobs created, run at
  once, turned off, deleted. A disk moves to another storage, even with the VM on.
- ESXi: volumes of each datastore, local users and permissions, and a shell.
- vCenter: its hosts and their VMs, with the pages of an ESXi server, and VMs moved from one host to
  another. Tried with a simulator only.
- Proxmox Datacenter Manager: its Proxmox VE servers show in the library, with their VMs, consoles,
  snapshots, tasks and shell.
- Plugins add their own actions to the servers of any type and to their VMs, and choose where and
  when they are offered. Plugins made for 1.2.8 and later still work.

Better:

- From two operations on, the status bar shows the overall progress. A click opens the list, each one
  with its progress and a Cancel button, and one to cancel them all.
- Connect With Another Account, on a disconnected server whose password is remembered.

Fixed:

- An image sent to Proxmox VE went through the system disk of the server, which filled up: the server
  slowed down and answered "got no worker upid". It now goes straight to its storage when signed in as
  `root@pam`; otherwise, the room on that disk is checked first.
- The CPU type of a Proxmox VE VM was a list with the same entry twice. The types the server knows
  are now offered.

## 1.3.2 (2026-12-28)

The Windows version gets most of what only Linux had: routed networks, VLANs, address
reservations, shared folders, suspension and copies from Proxmox VE.

New:

- On Windows, VMs are suspended when KVM Studio closes, and go on where they were at their next
  start.
- On Windows, VLANs, address reservations, the choice of the gateway given to the VMs, and NAT
  networks without a DHCP server.
- On Windows, routed networks, with the free Npcap driver.
- On Windows, folders of the computer shared with a VM, with spice-webdavd in the guest.
- On Windows, disks copied from a Proxmox VE server, to this computer or to another server. A copy that is
  cut goes on where it was.
- On Windows, Npcap and UsbDk install from KVM Studio: it downloads their own installer, checks it and
  opens it.
- On Linux, the update window has its Update button for a package installed without the repository too:
  KVM Studio adds the repository, then updates.
- The page of another KVM Studio opened in a browser shows the use of that computer to the
  accounts of the sharing.

Better:

- A click beside a window such as About no longer closes it.

Fixed:

- On Windows, scripts and files never reached the VMs of the computer, nor came back from them: they
  failed with "ask() got multiple values for argument 'path'". Those of the servers were not
  concerned.
- A script run in a very busy VM was declared failed, and stopped, as soon as the guest agent
  answered late once. KVM Studio now insists for two minutes while the script goes on, and says so
  when a restart of the VM cut it.
- On Windows, the guest agent is only talked to once the guest has opened its channel. KVM Studio
  tried before that too, and the connections piled up; it also gave a busy agent two seconds only.

## 1.3.1 (2026-12-28)

The Windows version catches up on snapshots and USB, Proxmox VE shows what fills its storages, and
the mouse of the consoles is yours to set.

New:

- On Windows, snapshots of a running VM with its memory, by hand or on a schedule. TPM and
  Secure Boot included.
- On Windows, USB devices of the computer in a running VM, with the free UsbDk driver.
- On Windows, a setting of the VM shows the guest the virtualization of the CPU or hides it. It is
  hidden from a new Windows guest, which would otherwise start a hypervisor of its own, run slower
  and refuse the snapshots of its memory. Existing VMs do not change.
- The pointer shown in the consoles is chosen in Preferences: dot, large dot, arrow, cross, circle or
  none.
- A click in a console can keep the mouse and the keyboard in the VM until Ctrl+Alt. The mouse goes
  in and out freely unless you choose this in Preferences.
- Servers are put in any order by dragging them above or below one another.
- VMs of Proxmox VE are locked and unlocked by hand (`root@pam`).
- A Storage tab for Proxmox VE: what takes the room in each storage, the largest first. The
  storages of the Summary tab lead there.
- An update says when it fixes security problems.
- Documentation: compatibility matrix, migration from VMware Workstation and VirtualBox,
  benchmarks anyone can run again, how versions and security fixes are made. New forms for the
  issues.

Better:

- The notes of a version are those of this file.

Fixed:

- On Windows, two VMs of the same network answered each other's ping, but their connections (file
  sharing, remote desktop, web...) were cut at once: always on a host-only network, often on a
  NAT one.
- On Fedora, Launch in Discover after an update opened the uninstall assistant instead of
  KVM Studio.
- On Windows, a SCSI disk could not be added to a running VM once its last one had been
  removed.
- The window that takes a snapshot gave a wrong reason when it refused a VM with UEFI on Debian,
  Ubuntu and Arch Linux. It is a limit of the UEFI they package.
- On a computer with a slow disk, KVM Studio gave up its first start after two minutes. It now
  waits five.

## 1.3.0 (2026-12-27)

Files and text to and from the virtual machines of your servers, and updates that take care of
themselves.

New:

- Files and folders between this computer and the running VMs of Proxmox VE and ESXi, both
  ways, compared once copied. Text too: in the console on Proxmox VE, with VM > Copy Text on
  ESXi.
- Install Guest Tools for these VMs: a CD sent to Proxmox VE, the CD of the server for a Windows on
  ESXi, one command for a Linux.
- A check at the start, in the background: programs, services and rights. A notice says what
  is missing.
- A newer version is proposed at the start. It can be skipped, or the check turned off in
  Preferences.
- The realm of a Proxmox VE account is chosen in a list. Saved servers are kept as they are.

Better:

- An update closes KVM Studio by itself and opens it again. The Windows setup no longer stops because
  KVM Studio is open.
- Whole folders come back from a VM, not only files.
- The login page and the sign-in windows name their fields for password managers such as KeePassXC.

Fixed:

- Drop-down lists opened in the wrong place in dialogs.
- The Network Lab Designer brought back a tab bar that had been turned off.
- The console of an ESXi VM could freeze the whole window, and closed after twenty seconds of
  a still screen.
- A browser could keep the page of the former version after an update, or stay on a page whose
  session was over.
- The command of the guest tools failed on a Linux server without a desktop.

## 1.2.9 (2026-12-27)

Windows 11 as it should be on a Windows computer, files dropped on the servers, a bridged
network from the first start, and a finishing pass over the interface.

New:

- TPM 2.0 and Secure Boot on Windows, for new VMs and for those already there. Snapshots,
  clones and backups keep both.
- Files dropped or pasted on a Proxmox VE or ESXi server: disc images, disk images, container
  templates, and any file on ESXi.
- A bridged network by default, with the NAT and host-only ones. It never cuts the network of
  the computer. On Wi-Fi, where a bridge cannot work, KVM Studio says so and offers NAT.
- Cores and threads per core, told apart in the settings, the assistant and the servers.
- The address this computer has on a virtual network can be chosen on Windows too.

Better:

- The Network Lab Designer is a tab. Each cable goes from a port to a port, and the warnings
  about DHCP share one line.
- The status bar follows the connection of the active tab.
- Drop-down lists look like the other fields.
- Breeze icons, and one main button in each view.
- Labels in the usual words of desktop virtualization. "CPU" everywhere.

Fixed:

- Escape on an open list closed the whole dialog.

## 1.2.8 (2026-12-25)

Whole networks drawn and shared, scripts for many machines at once, plugins, and errors that
say what to do. KVM Studio is now under the MIT licence.

New:

- Network Lab Designer (Tools): networks and virtual machines drawn, joined with the mouse,
  checked as you go, started and shut down together. A lab is exported to one file and imported
  from one.
- 802.1Q VLANs on the networks of this computer (Linux, libvirt 11.0 or later), and routed
  networks.
- Lab Library (Tools): ready-made labs, built here from your own installation images. Anyone can
  add theirs to the project.
- Scripts (Tools): sh, bash, Python, PowerShell and cmd scripts run in the virtual machines of
  this computer, of Proxmox VE and of ESXi, several at once, with their output as it comes.
- Plugins (Tools): another hypervisor, a check or an action, in a few lines of Python. Off until
  you allow them.
- Help > Diagnostics: what is wrong and what to do, the cause of the blue screens of Windows
  guests, and a report without names or addresses.
- Help > Check for Updates. A dot on the Help menu tells of a new version; Update installs it.
- Short tutorials in the windows of the recent features. They can be turned off in Preferences.
- A Flatpak, for the distributions without a package.

Better:

- Errors name what happened and what to do: "The disk is full" rather than "Error 28".

Fixed:

- Uninstalling on Ubuntu and Debian: it could not start for an account that libvirt refuses,
  and gave up without a word while automatic updates were running.
- Easy Install of Debian on a slow network left the guest agent and the updates out.
- Started with `--mode web`, KVM Studio came back in a window when it restarted by itself.

## 1.2.7 (2026-12-25)

Backups that bring everything back, accounts kept to some VMs, Debian and Fedora that
install themselves, VMs of Proxmox VE moved while they run, and a hunt for what goes wrong
when the power, the disk or libvirt fails.

New:

- A backup now holds the UEFI variables, the state of the TPM, the addresses of the network
  cards and the profile of the VM, and Restore puts them back. When one of them could not be
  read, the list of backups says so.
- An account of LAN sharing can be kept to the VMs you choose. It sees and uses those only.
- Easy Install for Debian and Fedora Server. Debian does without the Internet too.
- Move to Another Node, in the menu of a VM of a Proxmox VE cluster. A running VM keeps
  running, and its local disks go with it.

Stability:

- Settings, accounts, schedules and copies are really on the disk before the former file is
  replaced: a power cut no longer leaves an empty one.
- A backup cut on the way leaves the earlier ones alone and nothing half written behind.
- A full disk is named as such, and always ends the task that met it.
- libvirt restarted or stopped in the middle of a task: the task ends, and the watch over
  events, schedules and installations goes on afterwards.
- A VM that is being cloned, backed up or copied can no longer be deleted, moved or put back
  to a snapshot meanwhile.
- On Windows, a backup of a running VM cut by the end of KVM Studio made every other one
  fail until the VM was shut down.
- Moving a folder of the library that fails halfway is undone whole.
- Logging out right after the start could leave KVM Studio running, with the sharing port
  open.
- A backup or snapshot dated in the future, after a wrong clock, no longer stops the
  schedule. A snapshot that fails is tried again ten minutes later, not at each minute.

## 1.2.6 (2026-12-25)

libvirt repaired from the application, more of Proxmox VE in the library, and a Windows
setup that upgrades, repairs or uninstalls.

New:

- Help > Check This Computer says what is missing to run VMs and repairs the access to
  libvirt: it starts the service and lets your account use it at once, without logging out.
  The same button comes with the error when libvirt cannot be reached.
- The setup for Windows sees a version already there and asks: upgrade, repair or uninstall.
- Help > Report a Bug and Request a Feature open the right form on GitHub.
- A name of your choice for a server or another KVM Studio, when you connect or from its
  menu.
- Tags of the VMs of Proxmox VE, in the colours of the server.
- A padlock on the VMs that are being cloned, backed up or copied, on this computer and on
  Proxmox VE, with the reason.
- The full clone of a VM or template of Proxmox VE asks for its number, storage and pool.
- The tasks of a server show how far they are, those under way first.

Fixed:

- On Debian, Ubuntu and Kubuntu, the first start could not reach libvirt ("Permission
  denied") until the session was opened again, and the message named a service that these
  systems do not have.
- Without libvirt, the servers and the menus that do not need it work.
- Cancelling the clone of a remote VM now stops it on the server too.
- A window that filled the screen fills it again after full screen.
- On Windows, the first start after an installation showed nothing for up to minutes while
  the antivirus read the new files: the setup now does it. Removing it asks once, not twice.
- Over SSH or as a service, a warning about /dev/kvm that did not concern the VMs.
- Signing in to a server again no longer moves it to the end of the list.

## 1.2.5 (2026-12-25)

Bridged networks on Windows, keys and picture of the console, and the state of a KVM
Studio on another computer.

New:

- The KVM Studio of another computer has a page like the servers: processor, memory, disk,
  room for its VMs, version and uptime. It has to be in 1.2.5 too.
- Graphics card of a VM, in Settings > Options > General: virtio, or the standard one.
- Shift+F10 in the Hotkeys menu, for the command prompt of Windows setup.
- A right click on the empty part of the library offers a new VM or a connection.

Better:

- A window moved fast in a Windows VM is no longer cut in two: new Windows VMs get the
  virtio graphics card. For those you have, install the guest tools, shut the VM down,
  then choose virtio in its settings.
- Sizes are written the same way everywhere, in GB, or in GiB if you prefer.
- The tab bar stays hidden until you show it in the Preferences.
- Networks are listed with their type, and errors that repeat are grouped and can be copied.

Fixed:

- On Windows, no VM could be created on a bridged network, or moved to one: "network not
  found". Renaming a network now also changes the VMs and port forwards that use it.
- On Windows, Shift+F10 did not reach the VM and left Shift down in it, and Alt+F4 closed
  KVM Studio instead of the window in the VM.
- Ctrl and Alt could stay down in a VM after Ctrl+Alt gave the keyboard back.
- With several people on a console, a moving window left pieces of itself on the screen.
- The storages of a Proxmox VE server changed places at each refresh.

## 1.2.4 (2026-12-24)

Systems that install themselves, and work that survives the end of KVM Studio.

New:

- Easy Install (File menu and Home): Windows 11, Windows Server and Ubuntu Server install
  themselves. Choose the image, an account and a region; nothing else is asked. The New
  Virtual Machine assistant does not change.
- Diagnosis of the network, in the Virtual Network Editor: cards, gateway, names, DHCP,
  virtual networks, and an address or a port of your choice, with a hint for each problem.
- Scheduled backups and automatic snapshots are made while KVM Studio is closed too.
- A copy cut by the end of KVM Studio is offered again on Home and goes on from where it
  was: between machines, and files on their way to a VM.
- Copy and paste out of a Linux VM in a Wayland session (Plasma, Sway and others, not
  GNOME). Install the guest tools again in the VM to have it.
- Servers of the library can be put in folders.

Better:

- The settings of a shared folder say how to open it in a Windows guest, now that it was
  tried there: a service has to be started once.
- On Windows, the title bar follows the theme of KVM Studio.
- On Windows, the display goes through OpenGL on the graphics cards where Direct3D leaves
  black squares while something moves fast.

Fixed:

- Copying a disk over 2 GB to ESXi failed in 1.2.3: the disk was sent in pieces, which
  ESXi refuses. It is sent in one file again. If it is cut, that disk starts again.
- On Windows, starting a VM while others used the same virtual network could end that
  network, port forwarding included, until the next VM was started.
- With a QEMU older than 10.1, the refusal to take a snapshot of a running VM that has copy
  and paste says why.
- A VM just copied to a slow storage was refused as an unreadable image.
- A disc image too large for a Proxmox VE server filled its system disk. The room is now
  checked before anything is sent.

## 1.2.3 (2026-12-24)

More to read at a glance, and errors that say why.

New:

- Home shows the cores and threads of the processor (8C/16T), its model, and what the
  network cards receive and send. The page of a server shows its cores and threads too.
- The page of a VM lists its disks and their size, the same way for this computer,
  Proxmox VE and ESXi. In the library, the tooltip of a VM gives its processors and memory.

Better:

- When a VM does not start, the cause is said when it is known: disk not there, not
  readable, damaged or in use, no memory or disk space left, network stopped, missing
  bridge, no UEFI firmware that fits.
- Other failures show the message of the system or of the server at once, no longer folded.
- Help > Activity keeps the reason of each failure, passwords and tokens removed.
- An operation found again after the window is reloaded says which VM or server it is for.

Fixed:

- A missing disk or a missing bridge was shown as "libvirt cannot be reached".
- Pause was offered for the VMs of ESXi, which cannot do it.
- About twenty errors had no text of their own.

## 1.2.2 (2026-12-24)

What 1.2.0 left aside or did in part.

1.2.1 was tagged but never published: a fault on Windows was found just before. All of it
is here.

New:

- Bridged networks on Windows, through Npcap, a free driver you install once.
- Shared folders between a Linux computer and its VMs (VM settings > Add). A VM writes
  there with your rights, never as root.
- PCI devices given to a VM: graphics, sound and network cards, controllers. Only
  devices this computer does not use are offered.
- Several accounts for sharing on the local network, each with its password. An
  account can be limited to looking: consoles are then shown without mouse or keyboard.
- Signed APT, DNF and pacman repositories, and a package for Arch Linux. Updates come
  with those of the system.

Better:

- A copy from or to Proxmox VE or ESXi cut by the network goes on from where it was.
- Export to OVF, or of the disks alone in QCOW2, VMDK, VDI, VHDX or raw.
- On Windows, a VM can run during its backup.
- Every USB device can be connected to a VM on Linux, not only storage. What this
  computer uses stays with it; a keyboard or a mouse asks first.
- Each file of a release has an attestation of the build it comes from.

Fixed:

- On Windows, a Linux VM stopped as soon as it started on the Intel processors that have
  the AMX instructions (recent Xeon). They are no longer announced to VMs.

The single guest password of former versions becomes the account "guest". A KVM Studio
older than 1.2.2 connects with that account.

## 1.2.0 (2026-12-24)

Copies between every kind of server, backups, and a closer look at what KVM Studio
does.

New:

- File > Import reads OVA and OVF files, and VMDK, VDI, VHD, VHDX, QCOW2 and raw
  disks. It shows what was found, and what has no equivalent here.
- VMs are copied from and to ESXi servers, and between ESXi and Proxmox VE.
- VMs are copied from and to the KVM Studio of another computer, by the menu or by
  drag and drop. Both sides need 1.2.0.
- Backups (VM > Backups): whole copies in a folder of your choice, on demand or
  scheduled, checked, and restored as a new VM. On Linux the VM can run meanwhile.
- Labs: the VMs of a library folder start in the order you set, with pauses, and shut
  down in the opposite order.
- Automatic snapshots, free snapshot names and descriptions, their sizes, and the
  removal of snapshots left in a disk.
- Virtual Network Editor: a diagram of the networks and their VMs, addresses
  reserved for a card, and the VMs concerned named before a network is deleted.
- Help > Activity: operations under way with their speed and time left, and the log
  of what was done and what failed.
- Several files and folders at once in Copy Files, compared once copied.
- Proxmox VE: pools, users and permissions; containers, with their terminal and
  snapshots; the system journal. ESXi: tasks and events.
- The password of a server can be kept in the keyring of the system.
- Preferences > Interface lists the guests logged in, and logs one out.

More reliable:

- Copies check the room and the names first, compare digests at the end, and leave
  nothing behind when they fail. What a crash leaves is removed at the next start.
- A session with a server is renewed after the computer sleeps. A server that stops
  answering keeps its VMs in the library, greyed out.
- The console of a guest closes with their session, which lasts 24 hours at most.

Fixed:

- On Linux, a VM kept under a home folder closed to other accounts did not start. KVM
  Studio now lets QEMU go through those folders, and nothing more.
- The packages declare nftables, which port forwarding needs: it was missing on a new
  Debian 13.
- Names with accents in files sent to a VM of a Proxmox VE server.

What is still missing is in docs/LIMITATIONS.md, and what was tested in
docs/TESTS.md.

## 1.1.9 (2026-12-23)

Servers driven like this computer, files in and out of the VMs, and bridged
networks.

- A page for each server: processors, memory, storages, networks, disc images,
  latest tasks, shell, restart and shutdown.
- The settings of a VM of a Proxmox VE server add, change and remove disks,
  network cards and CD/DVD drives, its options and its boot order. New VMs
  there choose their number, pool, machine, processor type, VLAN and more.
- Snapshots of the VMs of a server.
- ESXi servers (File > Connect to Server): their VMs, consoles, settings,
  snapshots, datastores, disc images and networks. ESXi refuses changes under
  its free licence.
- The KVM Studio of another computer, shared on the local network, joins the
  library: its VMs are used from here with its guest password.
- Drag a VM to a Proxmox VE server, from a server to this computer, or from a
  server to another. The VM must be off; it is copied, never moved.
- Copy files between this computer and a running VM, here or on a Proxmox VE
  server, through the guest agent.
- Pause and resume a VM.
- Bridged networks (Linux): VMs join the network of a wired card of the
  computer, without a new card in the desktop's network menu. Not available on
  Windows yet. A VM and this computer do not reach each other through it.
- Sharing on the local network works in window mode too.
- The bar about copy and paste over a console can be closed, or turned off in
  Preferences > Interface.
- The mouse pointer of a console is drawn by this computer when the VM does
  not send its own, and new Linux VMs on a server get a display whose pointer
  follows the mouse at once.

## 1.1.8 (2026-12-23)

KVM Studio on Windows.

- An installer for 64-bit Windows 10 (1903 or later) and Windows 11, with QEMU
  included. VMs run on the hypervisor of Windows, which the installer can turn
  on.
- The library, the assistants, the console, the settings, snapshots, clones,
  templates, OVA export, NAT and host-only networks, port forwarding, sharing
  on the local network and Proxmox VE servers work as on Linux.
- Not available on Windows: TPM and Secure Boot (so the Windows 11 installer
  refuses to continue), USB devices of the host, suspending VMs, snapshots of
  the memory, and copying a VM from a Proxmox VE server. The interface hides
  or announces them. See docs/WINDOWS.md.
- New Virtual Machine warns when the chosen system needs a TPM that the
  computer does not provide.
- Fixed: a VM or folder name ending with a line break was accepted.
- Fixed: the uninstall assistant was in English whatever the language chosen.
- Fixed: the program could stay in memory after its window was closed.

## 1.1.7 (2026-12-23)

Templates, export to OVA, host resources, and Proxmox VE servers.

- Proxmox VE: File > Connect to Server lists the VMs of a server in the
  library. Start and stop them, use their console with copy and paste, change
  their memory and processors, clone them, make templates, create new VMs.
- Copy a VM from this computer to a Proxmox VE server, and from the server to
  this computer. The source is never changed. Copying to a server takes
  Proxmox VE 8.4 or later and a storage that accepts the content type Import;
  copying from a server reads the disks over SSH and takes the root account.
- The certificate and the SSH key of a server are shown before anything is
  sent to it. Its password is asked at each connection and never saved.
- Templates: VM > Manage > Convert to Template. A template cannot start, its
  disks are read only, and it is used to make full or linked clones. It can
  become a normal VM again as long as no linked clone depends on it.
- Export to OVA: VM > Manage > Export to OVA writes the VM to a single file.
- Home shows the processors, memory and disk of the computer: green, orange
  from 80 %, red above 95 %.
- The packages now depend on the OpenSSH client.

## 1.1.6 (2026-12-11)

An internal reorganisation, with no change to what KVM Studio does or shows.

- Everything that talks to the hypervisor (libvirt, the domain XML, qemu-img,
  the privileged helper) now sits behind one interface, in
  `kvmstudio.backend`. The rest of the application only goes through it, and
  a test keeps it that way. See docs/BACKENDS.md.
- Errors coming from the hypervisor are translated into typed errors before
  they reach the interface; the codes and messages shown are the same.
- New tests freeze the behaviour of the application: the answers of the API,
  the XML sent to libvirt and the commands run on the host. They were
  identical before and after the reorganisation.
- An in-memory backend, used by the tests, checks that the interface is
  complete, and a set of contract tests runs on it and on libvirt.
- Listing VMs and the library is slightly faster.

## 1.1.5 (2026-12-11)

Fixes to the memory slider of 1.1.4.

- The usual sizes are 512 MiB, 1, 2, 4, 8, 16 and 32 GiB, evenly spaced on the
  slider, each one named under it. The handle snaps onto them when it comes
  close, and stops anywhere in between for any other size. The arrow keys go
  from one usual size to the next, and the field below takes an exact value.
- The slider goes up to the memory of the host as people know it: a 16 GiB
  machine reports a little less because the firmware keeps some, and the
  slider used to stop at 12 GiB there.
- The names under the slider no longer run into each other.
- Settings of a VM: saving the preferences, from this window or another one,
  no longer throws away the changes being made in the dialog.

## 1.1.4 (2026-12-10)

Fixes, and one addition to the hardware settings.

- Telling a VM what guest system it runs, in Settings > Options > General, now
  applies that system's processor and clock configuration at its next start,
  instead of only recording the answer. A VM whose system was not recognised
  when it was created never received the Hyper-V enlightenments nor
  `localtime`: Windows then kept the virtual processors busy while idle and its
  clock was off by the time zone. The disk bus, the network card model and the
  video model are deliberately left alone, because changing them under an
  installed system stops it from starting.
- A virtual machine imported by Preferences > Workspace > Scan for Virtual
  Machines from its disks alone now gets a network card on the NAT network,
  like a VM made by the assistant. It used to be defined without any card at
  all, and nothing said so. VMs imported with their own libvirt definition keep
  exactly the cards that definition carries.
- A virtual machine whose disk is used where it is now keeps its own UEFI
  variables when the file sits next to that disk, instead of starting from an
  empty set: its boot entries and its Secure Boot keys survive the import.
  Inside the library the variables are written next to the disk, in the VM's
  own folder, rather than in libvirt's directory.
- The memory of a virtual machine is chosen on a slider that stops on the usual
  sizes, from 256 MiB to the memory of the host, with a field next to it for an
  exact value. It replaces the lone number field in the New Virtual Machine
  assistant and in Settings > Hardware > Memory. A VM carrying more memory than
  this host has keeps its size on the slider.

## 1.1.3 (2026-11-27)

Fixes, no new feature.

- Notification area icon (web mode): Switch to Window Mode and Quit no longer
  end KVM Studio when VMs are running, and "Do not show this again" is taken
  into account. An error in the icon or the window is now logged and shown
  instead of closing the application.
- The link printed in the terminal in web mode carries a single-use code,
  valid two minutes, never the session token.
- Shared console: from two people on, the guest keeps its resolution and
  each one sees the picture scaled to the window (View > Autofit Guest is
  greyed out meanwhile). This also ends the stale areas other people saw
  when one of them resized the guest.
- Copy and paste: text pasted into a guest no longer ends with a NUL
  character. The documentation explains why copying from a guest to the
  host needs an X11 session in Linux guests.
- New Windows VMs get the paravirtual TLB flush and IPI Hyper-V
  enlightenments, as virt-install sets them (not validated on a Windows
  guest). docs/WINDOWS.md lists the settings to check on an existing VM.

## 1.1.2 (2026-11-26)

Security fixes, no new feature. Updating is recommended, above all where LAN
sharing is used.

- Disks: the format of an existing disk is never read from its content; it
  comes from the definition of the VM that uses it, or from the file name.
  A guest may only use disks whose backing files are all in the library.
- Web mode: connections from other accounts of the computer are refused,
  and the browser is opened with a single-use code instead of the token.
- Web server: login attempts counted before the check, request sizes and
  connections bounded, WebSocket origins checked, security headers, TLS 1.2
  or later with AEAD suites only.
- LAN sharing certificate: two years, with the computer's addresses; made
  again before it expires and when the addresses change. Guests compare the
  new fingerprint (Preferences, Interface) once.
- The LAN sharing port is opened until the next reboot or firewall reload
  only, and closed when KVM Studio stops, even on a logout.
- Root helper: polkit is asked before anything on the system is looked at,
  connections are bounded, port forwarding rules are only listed for the
  libvirt group, and its systemd units are more confined.
- The launcher never imports code from the current folder.
- Releases carry a SHA256SUMS file; build inputs are pinned.
- With the VM tab bar hidden, My Computer in the library shows Home.

## 1.1.1 (2026-11-13)

- The VM menu and the right click on a VM of the library are one list: same
  entries, order, greyed out entries and shortcuts.
- Send Key, in the toolbar, the full screen bar and the VM menu, replaces
  Send Ctrl+Alt+Del. Its combinations are set in Preferences, Hotkeys (add,
  change, rename, remove, restore the defaults) and sent as key presses. A
  LAN guest gets the default list.
- Preferences, Memory: a limit in GB. When the running VMs hold more host
  memory than that, a notice shows once. Nothing is stopped or refused.
- Preferences, Interface: show or hide the VM tab bar.
- Open Folder Directory in the context menu of a library folder (owner only).
- Help, Documentation opens the project page.
- Preferences no longer scroll sideways (Running virtual machines list).
- The native window closes instead of freezing when the KDE compositor
  restarts after a crash (seen with DisplayLink screens when going full
  screen); the VMs keep running.
- python3-gobject and libosinfo are no longer package dependencies.

## 1.1.0 (2026-10-27)

- VM settings, Add > Hard disk: a new qcow2 disk in the VM folder, or an
  existing file, on a VirtIO, SCSI or SATA bus; added live when QEMU allows
  it. Remove keeps the file unless asked, and then deletes only that file.
  New q35 VMs get spare PCIe slots for devices added while they run.
- VM > Removable Devices lists the USB storage devices plugged into the host
  and connects one to the running VM, or disconnects it. A device mounted
  on the host stays with the host.
- View > Autofit Guest: the guest resolution follows the window and full
  screen, for a virtio display with a Wayland session.
- Notes of a VM in Options > General, kept in libvirt's description (shown
  by virt-manager too) and in the VM tab.
- Network adapter: Generate gives a new MAC address.
- New Virtual Machine from the context menu of a library folder.
- One Snapshot Manager entry in the VM menu and the VM's context menu.
- Dialogs move by their title bar.

## 1.0.0 (2026-10-26)

- Packages for Debian 13 and Ubuntu 26.04 LTS (.deb) next to the Fedora .rpm.
  When the program cannot start from the applications menu, a window shows
  why instead of nothing.
- Sharing on the local network (web mode): HTTPS on port 60443, a guest
  account with a password set in Preferences > Interface, the guest's rights
  checked on every request, the firewall port opened and closed for you, and
  a shared console that shows how many people are on it. A guest picks their
  own language in Edit > Language.
- Serial console next to the screen of VMs that have one.
- Snapshots: "Include RAM" choice, what libvirt cannot do shown beforehand,
  snapshots taken in the background with a Cancel button, and names checked
  as they are typed (letters without accents, digits, "-", "_", ".").
- Disks: size and space used in the VM settings, and Expand.
- New Virtual Machine with an existing disk: Browse button, and the disk used
  where it is, copied into KVM Studio or moved there after a confirmation.
  File > Open... starts from a disk image.
- File > Scan for Virtual Machines... (also in Preferences > Workspace) finds
  VMs in a folder tree and brings in the ones picked, their files left in
  place, copied or moved, with their library folders rebuilt.
- VMs already under a new VM location show up in their folders. A VM whose
  files lie loose in the library can have them put in its own folder; the
  library menu only offers to move files when there is something to move.
- After an installation from a CD placed first in the boot order, the VM
  comes back up on its disk: the CD moves behind it at the first reboot.
- Shut Down Guest on a VM that does not answer (firmware screen, system still
  starting): after 20 seconds, a notice offers Power Off.
- The library and the tabs follow each other: the active tab selects its VM.
- The interface is in English unless French is chosen, in Preferences or on
  the first page of the first-run assistant.
- Port forwarding no longer relies on a libvirt network hook, which SELinux
  blocked on Fedora and which could stop VMs from starting after virtnetworkd
  restarted. Upgrading removes it.
- Virtual network editor: Export opens a save dialog.
- The New Virtual Machine assistant could be closed by any click on it.
- After a kernel update, `kvm-studio --check` and the start screen say when
  KVM needs a restart; new VMs get a versioned machine type.

## 0.4.0 (2026-10-25)

- Virtual network editor: the host address can be anywhere in the subnet (the
  DHCP range moves off it); DHCP Settings choose the gateway announced on a
  host-only network (none, the host, or another address such as a firewall
  VM). Changes that restart a network list the running VMs using it and stop
  and start them again after a confirmation.
- NAT Settings > Port Forwarding: host port, type, VM IP address, VM port and
  description, written by the administrator; host address 127.0.0.1 by
  default. The rules live in KVM Studio's own nftables table, kept across
  network restarts.
- Snapshots: take, restore and delete, powered off or running with the
  memory, from the toolbar, VM > Snapshot and the Snapshot Manager.

## 0.3.0 (2026-10-25)

- VM settings, new Options tab: name and guest system, start with the host
  and the restart and crash actions, BIOS or UEFI, Secure Boot and TPM (with a
  warning and a confirmation for an installed VM), boot order per device by
  drag and drop or arrows, boot menu, and copy and paste on or off.
- View > Full Screen (Ctrl+Alt+Enter) shows the VM console alone on the
  screen; a thin bar at the top edge gives Exit, Send Ctrl+Alt+Del and the
  power menu. The whole window goes full screen with F11.
- Library folders move by drag and drop into one another, nested, with the
  files of their VMs; their display order is kept.
- When KVM Studio closes or changes mode, a reminder lists the VMs still
  running: libvirt and QEMU keep them running. Preferences > Workspace can
  ask, suspend or shut them down instead.
- Settings is the last entry of the VM context menu.
- The virtio-win help links to its documentation instead of the ISO itself.
- A console out of sight lets go of its stream after 15 s, saving CPU.

## 0.2.1 (2026-10-25)

- Windows guest tools: the KS_TOOLS CD now carries the virtio-win guest tools
  installer, copied from the virtio-win ISO set in Preferences, so a single
  CD/DVD drive is enough and Install-Tools.bat no longer reports a missing
  virtio disc. The dialog shows the drive used and tells apart a virtio-win
  ISO that is not set, missing, outside the ISO libraries (with a button to
  add its folder) or without installer.
- Preferences > Virtual machines: Browse button for the virtio-win ISO, and a
  ? button explaining what it is for, with the link to download it.
- Starting a VM shows the loading cubes over the firmware logo for a moment;
  a key or a click puts them away at once.

## 0.2.0 (2026-10-25)

- Clone a powered off VM from its context menu or from VM > Manage: full copy
  or linked clone, with a new name, new MAC addresses and the same hardware.
  The UEFI variables and the TPM state are copied after an administrator
  password. A VM with linked clones asks before starting and cannot be
  deleted from disk.
- ISO libraries can be added and removed in Preferences. Removing one takes
  back the access rights given to QEMU.
- The interface is in English, or in French when the desktop is in French; a
  choice is kept in Preferences.
- Redesigned interface: sober look, one frame for every assistant, menu
  entries of features still to come removed.
- Settings in the VM context menu (Ctrl+D).
- A VM tab always shows the VM name.
- VMs with a SPICE display get a single copy and paste offer.
- Animated cubes while the console connects.
- vnet* interfaces created by libvirt are kept out of NetworkManager.

## 0.1.0 (2026-10-24)

- First usable version, for Fedora.
