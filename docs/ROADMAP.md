# Roadmap

Development goes phase by phase. A phase starts when the CI is green and the
acceptance test of the previous one is signed off. The F-xx identifiers refer
to the [specifications](SPECIFICATIONS.md).

## Phase 0: foundation

Backend, frontend, configuration, libvirt connection, pywebview window, CI.
Exit criterion: the window lists the domains.

## MVP (Fedora)

F-01, F-02 (folders synced to disk, section 6.1.1), F-03, F-04, F-10, F-12,
F-20, F-22, F-24, F-30, F-31, F-33, F-34, F-35, F-40, F-41, F-52, F-53, F-60,
F-61, F-62, F-64, F-70, F-71, F-72, F-73 (without forwarding), F-76, F-77,
F-90, F-93, F-94 (window and local web mode), F-95 (.rpm and first run).

Order: UTF-8 copy and paste prototype, list and states, life cycle, library
folders, kvmnet networks and hiding, ISO picker, assistant, console with copy
and paste and guest tools, several network cards, .rpm package.

Exit criterion: an OPNsense lab with 3 network cards and a Windows 11 VM,
working copy and paste, host network applet free of stray interfaces.

## Before V1

Feedback from the 0.1.0 acceptance test: an English interface with French as
a choice, ISO libraries declared from Preferences through the
helper, removal of the access rights the helper granted, vnet* interfaces kept
out of NetworkManager, a redesign of the interface, and VM cloning (F-84,
brought forward from V2).

## V1 (Fedora, Debian 13, Ubuntu 26.04 LTS): done, version 1.0.0

Released on 2026-10-26: .deb package next to the .rpm, serial console,
snapshots, NAT port forwarding, disk expansion, existing disks used where
they are or brought into the library, folder scan for virtual machines,
sharing on the LAN with a guest account (F-100 to F-106).

Moved to V2: Easy Install (F-26), shared folders through virtiofs (F-65) and
network diagnostics (F-78).

## 1.1.0: done

Add and remove a hard disk in the VM settings, live where QEMU allows it;
USB storage devices of the host connected to a running VM (Removable
Devices); Autofit Guest for virtio displays; notes of a VM in its libvirt
description; Generate for a MAC address; New Virtual Machine from a folder's
context menu; one Snapshot Manager entry for a VM; dialogs moved by their
title bar.

Not delivered: live resolution change for Windows guests (the VirtIO GPU
driver only reads the size at startup) and for X11 sessions.

## 1.1.1: done

One definition for the VM menu and the right click on a VM; Send Key with
the Hotkeys list of Preferences; memory warning past a limit (Preferences >
Memory); the VM tab bar can be hidden; Open Folder Directory on a library
folder; Help > Documentation; Preferences fit their window; the native window
closes instead of freezing when the KDE compositor restarts; python3-gobject
and libosinfo are no longer required.

## 1.1.2: done

Security fixes, no new feature: disk formats never read from the content,
local accounts kept away from the web mode, bounded web server with
security headers and stricter TLS, polkit before any check in the helper,
LAN sharing port opened at runtime only, launcher hardened, release
checksums and pinned build inputs; My Computer shows Home when the VM tab
bar is hidden.

## 1.1.3: done

Fixes, no new feature: the notification area icon no longer closes KVM
Studio when switching mode or quitting with VMs running, and errors in the
icon or the window are shown instead of ending it; no session token printed
in the terminal; a shared console keeps the guest resolution; pasted text
without a trailing NUL; tlbflush and ipi for new Windows VMs, and a Windows
guests page.

## 1.1.4: done

Fixes: the guest system of a VM, set after it was created, now applies that
system's CPU and clock configuration; a VM imported from its disks
gets a network card and keeps its own UEFI variables. The memory of a VM is
chosen on a slider of common sizes, in the assistant and in the settings.

## 1.1.5: done

Fixes to the memory slider: the usual sizes from 512 MiB to 32 GiB, evenly
spaced and named, the handle snapping onto them, free sizes in between, and
the full memory of the host. The settings of a VM keep the changes in
progress when the preferences are saved.

## 1.1.6: done

Backend abstraction layer: the core speaks to the hypervisor through a common
interface, and libvirt is its only implementation. No visible change.
Other platforms: exploration, without commitment.

## 1.1.7: done

VM templates (F-87), export to OVA (F-86), resources of the host on Home, and
Proxmox VE servers (F-110 to F-114): their VMs in the library, consoles, new
VMs, and copies of VMs both ways.

## 1.1.8: done

KVM Studio on Windows 10 and 11: a second backend, which runs QEMU with the
hypervisor of Windows, and an installer. Its limits are in
[WINDOWS.md](WINDOWS.md).

## 1.1.9: done

A page and full settings for the servers and their VMs, ESXi servers (F-115),
the KVM Studio of another computer (F-116), drag and drop between computer and
servers (F-117), files in and out of the guests (F-68), bridged networks on
Linux (F-75).

## 1.2.0: done

Import (F-85), copies from and to ESXi (F-119) and another KVM Studio (F-123),
copies that are checked, resumed and cleaned up, activity (F-118), automatic
snapshots (F-83) and their care (F-120), network diagram and address
reservations (F-79), labs (F-121), backups (F-122), guests listed and logged out
(F-124), passwords in the keyring (F-125), access and containers of Proxmox VE
(F-126, F-127). What was tested, and how: [TESTS.md](TESTS.md). What does not
work: [LIMITATIONS.md](LIMITATIONS.md).

## 1.2.2: done

What 1.2.0 left aside: bridged networks on Windows (F-75), shared folders (F-65), PCI and
all USB devices (F-57), accounts and a role that only looks (F-100, F-128), copies with
servers that go on after a cut (F-119), exports to OVF and to disk images (F-86), backups
of a running VM on Windows (F-122), package repositories and Arch Linux.

## 1.2.3: done

Cores, threads, model and network on Home, disks on the page of each VM, the known causes
of a VM that does not start, the reason of failures in the activity log (F-118).

## 1.2.4: done

Easy Install (F-26), network diagnosis (F-78), copy and paste out of a Wayland session,
copies taken up after KVM Studio was closed (F-124), backups and snapshots while it is
closed, servers in folders (F-125), title bar of the theme on Windows.

## 1.2.5: done

Bridged networks on Windows, renaming a network as a whole, the keys Windows kept for
itself, whole pictures while a window moves (F-54, F-60), summary page of another KVM
Studio (F-116).

## 1.2.6: done

Check and repair of libvirt (F-98), upgrade, repair or uninstall in the setup for Windows,
display names, tags, locks and progress of the tasks of the servers (F-111).

## 1.2.7: done

Backups with the UEFI variables and the TPM (F-122), accounts kept to some VMs (F-129),
Easy Install for Debian and Fedora (F-26), live migration between the nodes of a Proxmox VE
cluster (F-130), and what a power cut, a full disk or a stopped libvirt leaves behind.

## 1.2.8: done

Network Lab Designer with VLANs and routed networks (F-135), lab library (F-136), script
manager (F-133), plugins (F-134), diagnostics and errors that say what to do (F-131), updates
(F-132), tutorials (F-137), a Flatpak, and the MIT licence.

## 1.2.9: done

TPM 2.0 and Secure Boot on Windows, a bridged network by default (F-71), cores and threads,
files dropped on the servers (F-138), the designer in a tab, Breeze icons, and a finishing pass
over the interface.

## 1.3.0: done

Files, folders and text to and from the VMs of Proxmox VE and ESXi, with their guest tools
(F-140), a check at the start (F-139), updates proposed at the start that close and open KVM Studio by
themselves (F-132), the realm of Proxmox VE in a list, and fields that password managers
recognise.

## 1.3.1: done

On Windows, snapshots with the memory and USB devices. The pointer of the consoles and a click that
keeps the mouse, servers put in order by hand, locking of the VMs and a Storage tab for Proxmox VE.
Compatibility matrix, migration guide, benchmarks, and release notes taken from the changelog.

## 1.3.2: done

The Windows version nearer to the Linux one: routed networks, VLANs, DHCP reservations, shared
folders (F-65), VMs suspended on close, copies from Proxmox VE, and drivers installed from KVM Studio.

## 1.3.3: done

Running VMs and snapshots moved between this computer, Proxmox VE and ESXi (F-145), several VMs at
once (F-146), backups and disk moves on Proxmox VE (F-147), vCenter (F-148) and Proxmox Datacenter
Manager (F-149), actions of plugins on servers (F-134).

## 1.3.4: done

Exports, imports and backups in the Flatpak, whose `qemu-img` lacked the formats they use.

## 1.3.5: done

Snapshots taken with the VM on and templates kept by the copies, managers that fold up in the library.

## 1.3.6: done

Windows of plugins, windows that can be resized, Npcap checked with the computer, scroll bars, and
the name of the application in the Task Manager.

## 1.3.7: done

A faster console, closing that waits for the suspension and says what cannot be suspended, serial port
and graphics card of existing VMs, details of VMs for plugins, snapshot buttons on servers, more
on the VMs of a Datacenter Manager, and vCenter tried with a real one.

## 1.3.8: done

Copies and backups that leave nothing behind when they are cut, warnings before a copy, Verify Backup,
and the lock keys of a VM in the status bar.

## Next

vCenter with several hosts.

A signed installer for Windows. Without a certificate, SmartScreen warns.

## Later

Bridged over Wi-Fi (F-74), thumbnails, Easy Install for other distributions.
