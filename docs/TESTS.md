# Tests of 1.3.8

What was tested, how, and what was not. Two kinds of tests are told apart:

- **automatic**: run by the CI at each change, on Fedora 44, Debian 13, Ubuntu 26.04,
  Arch Linux and Windows Server 2025, with real QEMU processes on Windows and libvirt's test driver
  on Linux; the servers are imitated;
- **real**: done by hand or by a script against real systems, before the release.

## Real systems used

| System | Version |
| --- | --- |
| This computer | Fedora 45, QEMU 11.1.3, libvirt 12.6 |
| Proxmox VE | 9.3.1, one node, and a cluster of two nodes in VMs |
| ESXi | 9.0.0, one host |
| Proxmox Datacenter Manager | 1.2.2, with one Proxmox VE server added twice |
| vCenter | 9.0.0, with the ESXi host above |
| Windows 10 | with Npcap 1.90, and as a guest, of ESXi too |
| Windows 11 | 25H2, as a computer with KVM Studio |
| Ubuntu 26.04.1 | server, libvirt 12.0, QEMU 10.2, as a computer with KVM Studio |
| Windows Server 2025 | the machine of the CI |
| Guests | Debian 13.7, Debian 13 with Plasma, Fedora Server 44, Ubuntu Server 26.04.1, Windows 11 24H2 and Windows Server 2025 (evaluation) |
| Debian 13.8 | as a computer with KVM Studio |
| Two computers with KVM Studio | Debian 13, system libvirt with AppArmor, as VMs of the Proxmox VE server |

## Real tests of 1.3.8

The VMs are Debian 13 with UEFI. At each start the guest compares its files with the digests made when
it was installed, and a program in it writes ten numbered lines a second: a copy that loses the last
changes of a running VM leaves a hole. The storage of this lab is slow and shared: the times are those
of a bad day, not a measure.

| Test | Result |
| --- | --- |
| VM of 10 GB (3.5 used), off, from this computer to Proxmox VE, and to ESXi | 25 and 31 minutes with other copies beside; starts, files identical |
| The same, running, from ESXi to this computer | 16 minutes; starts, files identical, none of 710 lines missing |
| The same, off, from Proxmox VE to this computer | 4 minutes; starts, files identical |
| The same, off, from ESXi to this computer | 19 minutes; starts, files identical |
| The same, off, from Proxmox VE to ESXi | refused twice while the ESXi was full of other copies, saying so; then 22 minutes; starts, files identical |
| The same, running, from Proxmox VE to ESXi | 7 minutes; starts, files identical, and the last of the 12112 lines is the one of the original |
| The same, off, from ESXi to Proxmox VE | 21 minutes; starts, files identical |
| The same, running, from ESXi to Proxmox VE, which was restarted on the way | 27 minutes; starts, files identical, none of 5672 lines missing |
| Disk of 50 GB with 40 GB of data, running, from Proxmox VE to this computer | 42 minutes; starts, the 40 files identical, and the last of the 11301 lines is the one of the original |
| The same disk, running, from this computer to ESXi | the first time it stopped at 91 %: a connection broken after a quiet moment was not tried again. Fixed: 95 minutes, with a backup beside; starts, the 40 files identical, and the last of the 14429 lines is the one of the original |
| The same disk, running, from ESXi to this computer, with the whole lab busy | 3 hours 18, of which 70 minutes for the ESXi to copy the disk; starts, the 40 files identical, and the last of the 77186 lines is the one of the original |
| The small one with a snapshot, off, to Proxmox VE, and to ESXi | 6 and 35 minutes; both start, files identical, no line missing. On Proxmox VE the snapshot is there, and going back to it gives the 250 lines of then. ESXi takes no snapshot, which is said |
| Windows 11 with BitLocker, TPM and Secure Boot, 23 GB used of 40, off, to Proxmox VE | the first time refused halfway for a room that was there, the second said to have failed while the VM was there: both fixed. The recovery key is asked once; BitLocker on, witness files identical |
| From KVM Studio for Windows 11, a small Linux VM, off: to ESXi, and from Proxmox VE back to Windows | 15 and 3 minutes; they start, files identical |
| The same from Windows to a busy Proxmox VE server | before: failed twice, once with the VM there, once with what was sent deleted too early. Now 9 minutes; starts, files identical. Two more from Fedora, 12 and 10 minutes |
| The same Windows 11, off, to an ESXi server busy with another disk | 2 h 13; the recovery key is asked, then it starts; BitLocker and Secure Boot on, no TPM there, witness files identical |
| KVM Studio killed while the disk of a VM that is off was prepared for Proxmox VE, taken up from Home, then the network cut for two minutes | says that the server is unreachable and keeps what was sent; taken up again, goes on at 39 %; starts, files identical |
| KVM Studio killed during the copy of a running VM, to Proxmox VE and to ESXi | before: a VM without its content stayed there. Now it is removed at the next connection, SSH of the ESXi is off again, the original has not stopped, and the copy is offered again |
| That copy started again, then the network cut for 40 seconds, to Proxmox VE and to ESXi | goes on by itself; starts, files identical, none of 2179 and 4215 lines missing |
| Disk of 50 GB with 40 GB of data, off, to Proxmox VE, which is restarted on the way | goes on by itself 40 seconds after the server is back; 43 minutes in all; starts, the 40 files identical |
| ESXi restarted during the copy of a running VM | before: the copy waited for ever, SSH being off again. Now it is turned on again and the copy goes on; starts, files identical, and the last of the 7149 lines is the one of the original. SSH is off afterwards |
| Library on a disk too small for the copy | refused at once from ESXi. Proxmox VE does not say what a thin disk holds: the copy stops when the disk is full, says so, and leaves nothing |
| KVM Studio killed during the backup of a running VM | before: QEMU went on writing a hidden file. Now it is stopped at the next start, the VM has not stopped |
| The same, with a Windows 11 | nothing is left, the VM has not stopped and its disks are not frozen |
| Backup of a Windows 11 whose agent took minutes to answer | before: 0 % with no end. Now it begins after a minute and shows where it is |
| KVM Studio killed during the backup of a VM that is off | nothing is left but a note of a few bytes, which the next backup removes |
| Backup to a disk too small | says that the folder has no room, nothing is left, the VM has not stopped |
| Verify Backup, on the same file with and without one bit changed in its middle | intact, then damaged, with the name of the disk |
| Export of a VM to a folder too small | the window says it before, with what is needed and what is free |
| A backup with one bit changed, restored; then the same backup, whole | refused before anything is made, with the name of the disk; restored in 6 minutes, starts, files identical, none of 4215 lines missing |
| Backup of a running Windows 11 with BitLocker, TPM and Secure Boot, 20 GB, verified, then restored on the same computer (Fedora) | verified in 11 minutes, restored in 43; no key asked, BitLocker on, TPM ready, Secure Boot on, witness files identical |
| The same backup restored on another computer (Debian 13), whose older libtpms cannot read this TPM | before: the VM did not start, with a technical message. Now the window says it beforehand, and the VM gets a new TPM: the recovery key is asked once, not at the next start; BitLocker on, witness files identical |
| KVM Studio started on a computer whose disk was saturated | before: it gave up after ten seconds. It now has four minutes; such a slow start did not come back to prove it |
| Update from 1.3.7 on Debian 13, a VM running | the VM has not stopped; settings, VM and notes are kept |
| Update from 1.3.7 on Windows 11, with the installer | settings are kept |
| Pointer of a Windows 11 with the virtio card | two by default. A setting of its driver leaves one, except over a text: explained in [Windows guests](WINDOWS-GUESTS.md#the-pointer), not applied |
| Caps Lock and Num Lock pressed in the console of a Linux and of a Windows 11 VM of this computer, and of a Linux one of Proxmox VE and of ESXi, left, entered again | the status bar follows, shows nothing outside, and agrees with the keyboard after the return |

## Real tests of 1.3.7

| Test | Result |
| --- | --- |
| From a key to its picture in a browser, 12 keys, median, on a VM that only writes what it receives | this computer: 88 ms before, 35 ms now. Windows 11, through a tunnel: 88 and 37 ms. Proxmox VE: 91 and 39 ms. ESXi: 26 ms, unchanged |
| The messages that make the picture come sooner, 300 of them on a Debian guest | the guest receives nothing; one press of Shift does reach it |
| Each graphics card of the list on a VM of this computer, with a serial port added | the seven start; with "None" there is no picture, as said |
| Snapshot buttons of the toolbar on VMs of Proxmox VE, ESXi and a Datacenter Manager: taken, gone back to, manager opened | done on the three |
| VM suspended to disk, then resumed, through a Datacenter Manager | done |
| Menu of a VM of a Datacenter Manager, before and after signing in to its server | before: it offers to sign in there, the address already filled in. After: the menu and the settings of Proxmox VE |
| Details asked by a plugin on a VM of this computer, of Proxmox VE and of ESXi | addresses, masks, gateways, DNS servers, disks and system; without the agent they are unknown, not empty |
| The published 1.3.6 updated to 1.3.7 on Windows 11 and on Ubuntu 26.04 | done; settings and VMs are kept. With a VM on, the setup for Windows stops without touching it |
| Windows 11: serial port added to a VM, card changed from standard to virtio | the VM starts with both, the Serial Console view is there; a card this QEMU does not have is refused |
| Windows 11: a running VM suspended as at closing, then started | it goes on where it was, with what was typed before |
| vCenter 9.0: sign-in, pages of the host, VM made with its disc image and its network, console and keyboard, suspension, snapshots with and without memory, going back, memory, new disk, removal | done |
| VM with a snapshot, off, copied from that vCenter to this computer, with it and without | done |
| VM and template copied from this computer to that vCenter | before: refused, "dcPath". Now done, the VM starts there, the template stays one, nothing is left behind |
| vCenter without any host | before: an empty page. Now it says so |

## Real tests of 1.3.6

| Test | Result |
| --- | --- |
| Example plugin `notebook` in a browser: its window opened from the menu of a VM, from its own menu and from its button of the toolbar | done; the title follows, the note is saved and still there afterwards |
| Its page tries to reach the interface, the storage of the browser and the session of KVM Studio | refused by the browser |
| The same window in the application itself on Linux (Qt), pulled by its edges and corners | done; its page has no way to the programs of the window either |
| 17 windows of KVM Studio made as small, then as large as they go | nothing leaves its frame, the lists take the room |
| Name of the processes on Linux | `kvm-studio` |
| The published 1.3.5 updated to 1.3.6 on Windows 10, KVM Studio open | it closes, is replaced and opens again by itself; the settings, the servers and the shortcuts are kept |
| Task Manager of that Windows | before: "Python". Now "KVM Studio" with its icon |
| Check This Computer on that Windows without Npcap | says it is missing and what does not work; its button downloads it and opens its installer. Once installed, the line says by itself that Npcap is ready |

## Real tests of 1.3.5

The VM of the copies is a Debian 13 of 3 GB, with one snapshot taken with the VM off and one while it
was running, with its memory.

| Test | Result |
| --- | --- |
| VM of Proxmox VE copied to this computer, then its snapshots gone back to | before: off after both. Now the one taken running starts the VM, the other leaves it off |
| The same VM copied from this computer to Proxmox VE, with its two snapshots | the same, and through Proxmox Datacenter Manager too |
| Template of Proxmox VE to this computer, and back to Proxmox VE | a template at each step |
| Template of this computer to another KVM Studio, 1.3.5 then 1.3.2, and back | a template at each step |
| Template of this computer to an ESXi server | arrives as a VM, said before the copy |
| VM of ESXi, off, to this computer | done |
| Proxmox VE, directly and through Proxmox Datacenter Manager 1.2.2, and ESXi 9.0.0: sign-in, console, start, snapshot, return, removal | done; the tasks of the server are listed through the manager |
| Library with Proxmox VE, ESXi and a Datacenter Manager with two servers: folded, page opened again, search, two VMs selected on different levels | what was folded stays so, the search opens it, the menu is for both VMs |
| Datacenter Manager stopped, then KVM Studio started again | its servers stay, greyed |
| Autofit Guest in the window of the application on a screen of 1920x1080, scale 100, 125, 150 and 200 %, plain, maximised, restored, full screen | the resolution of the guest never goes past the screen; nothing was changed |

## Real tests of 1.3.4

Only the Flatpak changed. On Fedora 45, with the libvirt of the computer; the CI does the same on
Ubuntu, except for the update.

| Test | Result |
| --- | --- |
| The published 1.3.3 Flatpak | qcow2 and raw work. VMDK, VDI, VHD and VHDX are unknown to its `qemu-img`, exports to OVA and OVF and the backups fail, `qemu-nbd` is missing: the issue as reported |
| Each format made and converted: raw, qcow2, VMDK (in one file, in several, as a stream), VDI, VHD (dynamic and fixed), VHDX | all done |
| VM exported to OVA, OVF, VMDK, VDI, VHDX, qcow2 and raw, then imported as a new VM | the disk comes back identical: same SHA-256 as the one it left from, both converted to raw |
| Backup of a VM, then restored as a new VM | the same, identical |
| A disk served by `qemu-nbd`, read, written, and taken up after a cut | done, identical |
| Update of the published 1.3.3 Flatpak to 1.3.4 | the settings are kept, the VMs of the computer are there |

## Real tests of 1.3.3

The VM of the copies is a Debian 13 of 3 GB with its guest agent.

| Test | Result |
| --- | --- |
| Running VM with snapshots: Proxmox VE 9.3.1 to itself, to this computer, and back | starts at its new place, its files identical, its snapshots there |
| Running VM of ESXi 9.0.0 with two snapshots to Proxmox VE | 8 minutes on a slow disk; files identical (SHA-1), both snapshots there, nothing left on the ESXi server |
| VM of ESXi, off, with two snapshots, to this computer | 4 minutes; starts, files identical, both snapshots there |
| Running VM of Proxmox VE to ESXi, whose SSH was off | 151 seconds; starts, SSH off again afterwards. Its snapshots stay, as said beforehand |
| Backups of Proxmox VE: made, listed, restored as a new VM and over the VM they come from, deleted | all done. Restored over another VM: refused by the server |
| Backup job created, run at once, turned off and on, deleted | done; only the number of backups asked for is kept |
| Two VMs selected and backed up from the page, then Stop All | one overall progress, one for each; both stopped on the server, no VM left locked |
| Disk of a VM moved from an LVM storage to a folder of Proxmox VE | done, qcow2 at its new place; with the VM on too, whose agent goes on answering. With snapshots: refused by the server, and said so |
| Volumes, users and permissions of ESXi | listed, a user and a role made and removed |
| Shell of ESXi | commands answer, it follows the size of the window, SSH is off again once closed |
| Proxmox Datacenter Manager 1.2.2: certificate shown, wrong password refused, servers, VMs, load, tasks, options, snapshots, power, console, shell | all work through it |
| Update of the published 1.3.2 to the package of 1.3.3, on Fedora 44 | the servers are still there with their names, and sign in without asking about their certificate again |
| vCenter, with the simulator: sign-in, hosts, VMs, power, settings, snapshots, networks, datastores, files, new VM, move to another host, session ended by the server | all work with vcsim |

## Real tests of 1.3.2

| Test | Result |
| --- | --- |
| Copy of a disk from Proxmox VE 9.3.1 to Windows 11 | the key of the server is shown, a wrong password is refused, 400 MiB arrive identical, a copy that is cut goes on where it was, nothing is left on the server |
| Folder shared with a Debian 13 VM by the Windows engine, on this computer | read and written, folders, accents, renames, a file of 30 MB identical both ways, back by itself after a restart of the VM |
| The same with a Windows 10 VM and spice-webdavd 2.4 | drive Z: comes by itself once installed; programs, dates, accents, renames and a file of 80 MB identical both ways |
| Page of another computer in a browser, over HTTPS, with an account that can only look | the CPU, memory, disk and network of that computer are shown |
| Click beside the About window, in that browser and in the window on Windows 10 | it stays; Escape closes it |
| Update of the published 1.3.0 installed from its file, in a new Fedora 44 without the repository | the repository is added, its signature checked, 1.3.1 installed |
| Npcap installed from Add Bridged, on a Windows 10 without it | downloaded, its publisher shown by Windows, its own installer goes to its end; the window then lists the card by itself and the bridged network is made |
| Routed network on that Windows 10 with Npcap 1.90, a VM played by a script | the VM and another computer reach each other both ways, through one router and without NAT |

## Real tests of 1.3.1

| Test | Result |
| --- | --- |
| Launch from the application centre of Fedora, reproduced with the files of its package | it chose the first menu entry in alphabetical order, the uninstall assistant. KVM Studio is now the only one it sees |
| Pointers and locked mouse in the window, on X11 and Wayland | each pointer shows; a click keeps the mouse and the keyboard, Ctrl+Alt gives them back |
| Two servers dragged above and below one another | the order changes both ways and is written down |
| Lock and unlock of a VM on Proxmox VE 9.3.1 | the server refuses to start a locked VM; unlocked, it starts |
| Storage tab on Proxmox VE 9.3.1 | the volumes of each storage with their size and their VM; a click in Summary opens the right one |
| Snapshot with the memory on the Windows of the CI, with its hypervisor on: Linux VM with UEFI, TPM, 4 CPUs | taken and gone back to twice in a row: the programs go on, each CPU works, the clock is right, the disk, the network and the TPM are as they were |
| The same from the window of KVM Studio, on Windows 11 | taken and gone back to; the window still said that the memory could not be kept: fixed |
| Removable Devices on Windows 11 without UsbDk, then with it | the menu proposes to install it; once installed, the devices are there without a restart |
| USB disk given to a Linux VM on Windows 10, with UsbDk 1.0.22 | the VM reads it and writes a file on it; given back, Windows reads that file. With a file of the disk open in Windows, it is refused with the reason. No snapshot of a running VM as long as it has the disk |
| Snapshot of a running VM on that Windows 10, with a very slow disk | it failed and left the VM paused: QEMU needed more than 30 seconds to write what was waiting. Corrected; the correction was tried with a QEMU held still for as long as needed, in the automatic tests, not again on that computer |
| Two Linux VMs on the NAT and host-only networks of Windows 11, with iperf3 | cut at once with the QEMU of 1.3.0, as on the CI: the gateway answered too, in place of the other VM. Corrected in our QEMU: every transfer goes to its end on both networks |
| Setup of 1.3.1 over the published 1.3.0, on Windows 11 | the VM, its snapshot and its settings are still there |
| Images made for other software: an `.ova` for VMware, a `.vdi` and a `.vmdk` of MikroTik CHR 7.25.3 | imported, started, each gets an address |
| Snapshot of a running VM with UEFI on Ubuntu 26.04, by the CI | refused by libvirt: the UEFI of Ubuntu keeps its variables raw. The same with raw variables on Fedora. A [limitation](LIMITATIONS.md#virtual-machines), written down since |
| Published 1.3.0 updated to the published 1.3.1 by the application, on Ubuntu 26.04.1 and Windows 11 | 29 seconds on Ubuntu, from the repository. On Windows, 1.3.0 proposes 1.3.1 at its start, downloads it, closes, and opens again in 1.3.1 after 75 seconds; the VM and its snapshots are still there. KVM Studio ran as administrator for this: nobody was there to answer the permission window of Windows. Left without an answer, it changes nothing and the update is proposed again |
| Upgrade of the .deb from 1.3.0 on Ubuntu 26.04.1 | works; a VM and its snapshot are still there |

## Real tests of 1.3.0

| Test | Result |
| --- | --- |
| Files and a folder, with accents in their names, between this computer and a Debian and an Ubuntu of Proxmox VE | identical both ways |
| The same with a Debian 13 with Plasma and a Windows 10 on ESXi | identical both ways. A wrong password, a folder without rights and a missing folder are refused with the reason. The password of the guest is in no file of KVM Studio |
| Copy Text on ESXi: Plasma on Wayland, Windows 10 | accents, quotes, Chinese characters and 300,000 characters identical both ways |
| Install Guest Tools on Proxmox VE, Ubuntu Server 26.04.1 | the CD is sent, the command installs, the agent answers. It found that the command needed a desktop: fixed |
| Install Guest Tools on ESXi, Windows 10 | the CD of the server goes in, `setup.exe` installs, the window sees the tools answer |
| Console of ESXi on a screen that does not move | still there after 39 seconds; it closed after about 20 before |
| Update on Ubuntu 26.04.1 with a package of this version given an older number, from the window that proposes it | installs 1.2.9 from the repository and starts again by itself |
| Published 1.2.9 updated to the published 1.3.0 with Help > Check for Updates, on Ubuntu 26.04.1 and Windows 11 | installed in 18 seconds on Ubuntu, then restarted by hand. On Windows, 1.2.9 opens the setup, which closes KVM Studio by itself and goes to its end |
| Setup of 1.3.0 on Windows 11 with 1.2.9 open | KVM Studio closes in four seconds, is replaced, and opens again. No message. The same when KVM Studio was started two seconds before |
| The same setup with a VM running | the question of KVM Studio is in front; left running, the VM is not touched and the setup says why it stops. Two defects found there and fixed |
| Sign-in to Proxmox VE with the realm list | `root` with Linux PAM, and an account made for the test with Proxmox VE. The wrong realm is refused. `root@pam` typed whole still works |
| KeePassXC with its browser extension, in Chromium | the login page is recognised and filled, and so are the sign-in windows. KeePassXC as Secret Service keeps and gives back the password of a server. Its Auto-Type fills the window of KVM Studio |
| Snapshots, full and linked clones, export, import, backups of a VM on and off, restored; each disk compared with the original | identical every time. An archive cut or changed by one bit is refused, and nothing is left behind. An export and a clone cancelled leave nothing |
| A small VM copied to Proxmox VE and back, to ESXi and back, with a snapshot taken and reverted there | the same disk after each round trip; nothing left on the servers once deleted |

## Real tests of 1.2.9

| Test | Result |
| --- | --- |
| Windows 11 with the QEMU built by the project: a VM with Secure Boot and TPM made, started, stopped, started again | the TPM and the UEFI variables are written, and kept from one start to the next. Snapshots, clones, backups and the networks of the Windows version tried there too. In emulation: this computer is itself a VM without its own virtualization |
| The same on the Windows of the CI, with its hypervisor on: a Linux VM with UEFI, a TPM, 2 cores of 2 threads; then a VM with Secure Boot | a first run found that no VM with a TPM started there: fixed in our QEMU. The TPM now answers a command sent from the guest, the guest sees the threads two by two, and the firmware of Secure Boot starts |
| Default networks on Ubuntu 26.04.1 | kvmnet0 made on its wired card, kvmnet1 and kvmnet8 beside it; asked a second time, nothing changes. Its address and route are the same afterwards, and no connection to another machine was lost: 135 out of 135 while the networks were made, 818 out of 818 while a VM used the bridge |
| VM started on kvmnet0 | gets an address from the real DHCP server of the network |
| VM with 2 cores of 2 threads, Ubuntu 26.04.1 | libvirt and QEMU get them so |
| Address of the host on a NAT network moved from .1 to .254 | the bridge has it at once |
| ISO, QCOW2 and container template sent to Proxmox VE 9.3.1; the same and a text file with accents, a space and brackets in its name to ESXi 9.0.0 | all there, with the right size and kind, then deleted. A storage that does not take a kind, and a text file for Proxmox VE, are refused with the reason |
| Upgrade of the .deb from 1.2.8 to 1.2.9 | works |
| Every window and tab, light and dark | looked at in captures, with one main button at most in each |

## Real tests of 1.2.8

| Test | Result |
| --- | --- |
| Removal on Ubuntu 26.04.1, as reported | reproduced: it waited without a word when another program held the package manager, and stopped when libvirt did not answer. Fixed, then removed with libvirt stopped and the package manager held by another program for 30 s: it waits, and no file is left but the address of the repository |
| Update from the application, Ubuntu 26.04.1, a package marked 1.2.6 against the repository of the project | 1.2.7 found, installed in 22 s. It then came back in a window although started in web mode: fixed |
| Update from the application, Windows 11, its number changed to 1.2.6 | the certificate of GitHub was refused: a new Windows gets its authorities as it goes. Fixed, then 1.2.7 found, its setup downloaded, checked and started in 8 s. Its windows were not clicked through |
| Windows 11: lab "Company network with a firewall" imported, started, removed; a lab with VLANs | four VMs and four networks, without a system in them; the second is refused with the reason. A second import did not know its own networks, and the diagnostics of the networks stopped without Npcap: both fixed |
| Script run in a Windows guest here, in a Linux VM of Proxmox VE and in one of ESXi | output and exit code shown; stopped halfway on each of the three |
| Blue screen caused on purpose in a Windows guest | found by the diagnostics, with its code and what to do |
| Example plugin, against another KVM computer over SSH | its VMs listed, started and stopped; a wrong address is explained |
| Lab "Kubernetes cluster" of the library, three Debian 13.8 that install themselves | about 15 minutes; its scripts make a cluster of three nodes, all ready. After a restart they were not: the swap came back. Fixed, and they are |
| Lab "VLANs behind one router" of the library | each PC installs itself through its own VLAN, gets its address there, and reaches the other VLAN and the Internet through the router only. On a busy computer one PC had been left without the guest agent: fixed, and installed again |
| VLANs of two VMs that run, libvirt 12.6 | VLANs 10 and 20 do not see each other, two cards in 10 do; changed without a restart; a card with 10 and 20 reaches both |
| Routed network | made, and this computer reached from the VM |
| Start and Shut Down of a whole lab, export, then import on the same computer | in the order of the lab; the networks already there are used again |
| Flatpak, on Fedora 45 and Ubuntu 26.04.1 | on Ubuntu, a VM with UEFI made, started and deleted. On Fedora, sees the VMs of the computer, imports a small lab, starts, takes a snapshot, powers off and deletes. The guest tools CD was not tried from it |

## Real tests of 1.2.7

| Test | Result |
| --- | --- |
| Easy Install, Fedora Server 44, UEFI | nothing asked; login over SSH with the chosen account, language, keyboard and time zone right, guest agent there, CDs taken out, answers deleted |
| Easy Install, Debian 13.7, UEFI, with the Internet | the same |
| Easy Install, Debian 13.7, BIOS, on a network without the Internet, then without a network card | both finish without a question. Five faults found on the way (mirror, keyboard, SSH server, a source that waited for a CD, a keyboard the installer does not know): fixed, then installed again |
| Backup of a VM with UEFI, Secure Boot and TPM, running then off, the VM removed, then restored. Debian 13 with QEMU 10.0 and Ubuntu 26.04.1, system libvirt with AppArmor | UEFI variables and state of the TPM identical (SHA-256), same address of the card, the VM starts |
| The same backup read by Proxmox VE (`qm importovf`) and by ESXi | both read it and pass over what is ours. Read only, not created there |
| Move of a running VM between two nodes, both ways, disk on a local storage | 61 s and 40 s, the VM never stopped |
| The same, cancelled halfway | the VM stays where it was and runs; the next move works. The server keeps an unused disk on the target node |
| KVM Studio killed during a clone, and during a backup of a VM, off then running | the earlier backup is there and readable; what was half made is removed at the next start |
| Backup to a disk that fills up | refused with the reason, nothing left behind |
| Folder of the state of KVM Studio on a full disk, during a clone | the clone ends well |
| libvirt restarted, then stopped for 12 s, during a clone, and a VM running | the task ends, the VM still runs, the list comes back by itself |
| VM deleted, or backed up a second time, during its backup | refused with the reason; powered off meanwhile, its backup ends and is identical to the disk |
| Setup of 1.2.7 on Windows 11 with 1.2.6 there | upgraded |
| Windows 11: KVM Studio killed during the backup of a running VM | a first run showed that the next backup was refused until the VM was off: fixed. The earlier backup is there, nothing half made is left, and the next backup works with the VM still running |
| Windows 11: that backup restored | UEFI variables identical, the VM starts |

## Real tests of 1.2.6

| Test | Result |
| --- | --- |
| New Ubuntu 26.04.1, 1.2.5 installed, session already open | "Permission denied" on the libvirt socket, as reported |
| The same with 1.2.6, Repair pressed in the interface, administrator password given | libvirt answers at once in the same session; the account is in the group. After a restart, the access comes from the group alone |
| The same with the libvirt service stopped and turned off | started, turned on, and it answers |
| On that Ubuntu, a VM created, started, stopped, then cloned | works; the source is locked until the end of the clone |
| Setup of 1.2.6 on Windows 11 with 1.2.5 there | offers the upgrade or the removal; upgraded, and it starts |
| The same setup again, a file of the application deleted | offers the repair; the file is back |
| The same over a newer version (its number changed for the test) | refuses to replace it, offers the removal; removed |
| Window that fills the screen, full screen, and back (Windows 11) | a first version of the correction broke full screen there: fixed, fills the screen again |
| Proxmox VE: display name, three tags, two of them with a colour set in the datacenter | shown with these colours in the library, and with their names on the page of the VM |
| Proxmox VE: full clone of a VM, then of a template, with number, storage and pool | made where asked, in the pool. The new VM has its padlock until the end; the progress goes up in the Tasks tab |
| Proxmox VE: clone cancelled | stopped on the server, no disk left there |
| ESXi: display name, tasks | a snapshot taken and deleted there show with their name |
| Window that fills the screen, full screen, and back (Fedora, X11) | fills the screen again |

## Real tests of 1.2.5

| Test | Result |
| --- | --- |
| Bridged network on Windows 10 with Npcap: a VM created on it, then moved to it, then the network renamed | refused by 1.2.4 with "network not found"; the VM now gets an address from the real network, before and after the new name. NAT and host-only too. The VMs started from the network, without a system |
| Keys on Windows 10, to a Debian guest that writes down what it gets | F10, Shift+F10, Alt+F4 and Alt+Space reach the guest, from the keyboard and from Hotkeys; Alt+Tab, Ctrl+Esc and the Windows key stay with this computer; no key stays down |
| A window in constant movement in a Windows 10 guest, each picture compared at the output of QEMU and in the console, 1 and 2 people | standard card: 67 to 73 % of the pictures cut in two, already at the output of QEMU. virtio: 1 to 3 %, at the same rate |
| The same in a Debian guest with Plasma and virtio, 1 person, scaling, console resized and guest resolution changed meanwhile | no broken picture |
| The same with 3 people, QEMU 11.1.3 | more than a quarter of the screen could stay wrong after the movement; nothing wrong left after any of 12 stops with the repair. During the movement, pieces can still show |
| Console on Windows 10 taken out of full screen while its text scrolls | the last picture is right |
| Page of another KVM Studio, from Windows 10 to Debian 13 over HTTPS | in 1.2.4 it says that the other one is too old; in 1.2.5 it shows processor, memory, disks and uptime |

## Real tests of 1.2.4

| Test | Result |
| --- | --- |
| Easy Install, Ubuntu Server 26.04.1 | nothing asked; login over SSH with the chosen account, keyboard, language, time zone, guest agent; CDs taken out, answer files deleted |
| Easy Install, Windows 11 24H2 | nothing asked; the password is asked at the first start, login with the chosen account, keyboard, region and time zone right, guest agent there, CD taken out, answer file deleted. A first run had shown that Windows opened the session by itself: fixed |
| Easy Install, Windows Server 2025 | the same. This run showed that Windows kept a copy of the answers, password included, in the VM: fixed, then installed again from nothing, and no password is left in it |
| Windows 11 and Windows Server 2025 that froze in the test machine, a virtual machine itself | cause found: the clock of that machine, see [WINDOWS-GUESTS.md](WINDOWS-GUESTS.md#when-this-computer-is-itself-a-virtual-machine). With the other clock, both install and run without freezing |
| Shared folder in a Windows 10 guest, WinFsp 2.2 | a drive, there again after a restart; written, read, renamed, files identical (SHA-256). Of two folders, only the first shows up |
| Copy and paste both ways, Windows 10 guest | works, accents included |
| Copy from Proxmox VE to this computer, KVM Studio killed on the way | taken up, disk identical (SHA-256) |
| Copy from Proxmox VE to ESXi, KVM Studio killed twice | taken up, disk identical (SHA-256) |
| Copy from ESXi to this computer, killed while receiving, then while converting | taken up both times, disk identical (SHA-256). A first try found that a new disk was refused on a busy storage: fixed |
| Files to a VM of Proxmox VE and back, names with accents, spaces and an apostrophe, KVM Studio killed on the way | taken up, files identical. Files fetched before the cut were fetched twice: fixed |
| Backup and automatic snapshot with KVM Studio closed, Debian 13, package of 1.2.4 over 1.2.1 | the backup made by the timer of the session, the snapshot by the service it starts, nothing left running. A VM with copy and paste takes no snapshot with memory there: its QEMU, 10.0, refuses |
| Copy and paste both ways, Debian 13 with Plasma | in a Wayland session with the new program, in an X11 session as before |
| A VM with three cards on three networks | an address on each; the diagnosis names them all, and tells a closed port |
| Two real servers put in a folder, page reloaded | they stay there |
| Disc image sent to a Proxmox VE server whose disk is full | refused before anything is sent |
| Port forwarding on Windows, which failed once in a while | cause found: QEMU ends when a frame reaches a card it does not listen to yet. On Windows Server 2025, under load, 593 rounds out of 780 failed before, none out of 800 after |
| Code of the bridged network on Windows, alone, without a card | carries 770 Mbit/s to the VMs and 6.8 Gbit/s from them: the 10 Mbit/s of 1.2.2 came from the test machine |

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

## Since 1.3.1, on the machines of the CI

| Test | Result |
| --- | --- |
| A script run in a Linux VM of a Windows computer, a file sent to it and fetched back | they never worked on Windows: fixed. Now part of the automatic tests, with a real VM |
| Easy Install of Windows Server 2025 on Ubuntu 26.04, with a desktop and without | both install themselves, and their guest agent answers |
| The same on Windows Server 2025 | both install themselves, but with a desktop not each time: 3 times of 6 in the last runs the VM stopped in the second half of its installation, one CPU busy, with either graphics card. These computers are VMs themselves, where [Windows Server 2025 can freeze](WINDOWS-GUESTS.md#when-this-computer-is-itself-a-virtual-machine); it was not tried on a real one |
| Snapshot with the memory of that Windows Server, on Windows | taken and gone back to, the file written before is there |
| A script cut in that Windows Server | the message says that it was cut, with what it had written |

## Not tested for real

- In 1.3.8: copies whose server really loses its power: it was restarted, and KVM Studio killed. A
  server silent for minutes, one that answers too late, and the long start on a saturated disk were
  seen to fail, then corrected. The same copies pass since, but whether the server was as late again is
  not known; the long start was not reproduced. Copies of large disks from and to KVM
  Studio for Windows, whose test computer has no room. Two pointers on the desktop of a
  Linux of Proxmox VE.
- In 1.3.7: closing with a VM that has 3D acceleration or a PCI device of the computer. This computer
  has neither: the refusal of QEMU was imitated, from its own words. A VM moved between two hosts of a
  vCenter: there is one host here.
- In 1.3.6: Windows 11, where the only computer at hand did not answer: its Task Manager and the check of
  Npcap were seen on Windows 10 only. The window of a plugin on Windows, where the engine that shows
  it is the same as on Linux.
- In 1.3.5: a real vCenter. The only one at hand never finished its installation, and nothing
  answers on its ports. Its hosts in the library were tried with vcsim, its templates with an imitated
  server only. Two servers of a Datacenter Manager that are really different.
- In 1.3.4: copies from and to ESXi with the Flatpak, which go through VMDK too, and the moves of
  running VMs with it: no server was on. Their automatic tests, with an imitated server, pass in the
  Flatpak. The VMs of the exports and backups hold a disk of random data, not a system.
- In 1.3.3: a real vCenter. The simulator has neither consoles nor copies of VMs, so these were
  never run there. The move of a VM between two servers of a Proxmox Datacenter Manager stops
  before its end here, because both are the same Proxmox VE server. The restart of a server through
  that manager. The
  example plugin with its new actions, only against the test driver of libvirt.
- In 1.3.2: a routed or bridged network of Windows on a real network card with a whole VM, only in a
  Windows that is a VM itself. The installation of UsbDk from KVM Studio: only its download and its
  signature. A shared folder in a Windows guest of a Windows computer: the Windows engine was run on
  Linux for it, and on Windows the automatic tests share one with a small Linux. The update from an RPM
  installed without the repository was run by its administrator part, not with a click in the window.
- In 1.3.1: USB on Windows with other devices than a disk, and that disk was one made by QEMU,
  because these Windows computers are VMs. Snapshots with the memory of a guest with a
  hypervisor of its own on an AMD CPU. The Flatpak started from Discover: the choice Discover makes was
  reproduced with its files.
- In 1.3.0: Copy
  Text with GNOME, or on X11. Guest tools installed on a Windows of Proxmox VE with the CD
  sent to it. Realms other than `pam` and `pve`. Text in the console of Proxmox VE was not
  tried again.
- In 1.2.9: Windows 11 installed with the new TPM of the Windows version, and BitLocker in it.
  Threads per core on a Windows computer with an AMD CPU. A
  computer that only has Wi-Fi: only in the automatic tests. Files dropped with a real mouse
  from a file manager onto a server: the sending was tried, the drop only in the automatic
  tests. The drop-down lists on Debian 13.
- In 1.2.8: the labs "Active Directory", "Security operations centre" and "Company network
  with a firewall" were imported, not built with their systems. VLANs on another
  libvirt than 12.6. The drawing of the designer and the scripts on a Windows computer: only
  in the automatic tests.
- In 1.2.7: a backup restored on a computer with another UEFI firmware. The move
  between nodes of a VM on a shared storage. Easy Install with a DVD image of Debian, and
  with other versions than those above. A real power cut: the process was killed instead.
- In 1.2.6: the repair on Kubuntu itself, only on the Ubuntu server it shares its packages
  with; the padlock during a migration, an import or a backup of Proxmox VE.
- In 1.2.5, Shift+F10 in the real setup of Windows 11, and a network card without a link
  during that setup, which could not be reproduced.
- A graphics card given to a VM, and a real USB device other than storage.
- The title bar and the display through OpenGL on Windows, on a real screen with a real
  graphics card: only that the settings are passed on.
- Npcap over a real network card.
- Copy and paste out of Sway or another Wayland session than Plasma.
- Clusters of Proxmox VE with more than two nodes, and versions older than 9.
- ESXi 7 and 8, and a host under the free licence.
- KWallet: only GNOME Keyring was.
- Copies of disks larger than 50 GB.
- The delay of the console was not measured again against other software.

## Where each request stands

**There**: worked before 1.2.0. **New** or **better**: done and tested in 1.2.0 or later.
**Partial**: read the last column. **No**: not done.

| Subject | State | What remains |
| --- | --- | --- |
| Separate connectors, one interface | there | |
| Library with servers, state, version | better | a server listed twice is recognised by its address only |
| Reconnection, silent servers | better | |
| Page of a server | better | no graph over time |
| Proxmox VE administration | better | groups, custom roles, realms and tokens; making containers |
| Live migration between nodes | new | inside one cluster |
| Running VMs and snapshots moved between this computer, Proxmox VE and ESXi | new | a short stop at the end; no snapshots to ESXi; the memory of snapshots stays behind; from Linux only |
| Several VMs at once, one progress for all operations | new | |
| Backups, jobs and disk moves of Proxmox VE | new | containers are listed only |
| vCenter | partial | one host only; moves between hosts not seen |
| Proxmox Datacenter Manager | partial | what it does not hand on; a move between two of its servers was not seen to its end |
| Actions of plugins on servers | new | |
| ESXi administration | better | what its licence refuses |
| Copies between all systems | better | to or from another KVM Studio, the VM must be off |
| Templates copied as templates | new | ESXi has none |
| Progress, speed, cancel, digests, room, cleanup | new | |
| Taking up a cut copy | better | a disk on its way to ESXi starts again |
| Import of OVA, OVF and disks | new | |
| Export: OVA, OVF, disks alone | better | |
| Virtual hardware, cores and threads | better | |
| TPM and Secure Boot on Windows | new | |
| Files sent to servers | better | Proxmox VE only takes images and container templates |
| Snapshots: tree, names, sizes, lost, automatic | better | none with UEFI on Debian, Ubuntu and Arch |
| Suspended when KVM Studio closes | better | Windows included since 1.3.2 |
| Bridged on Linux | better | no Wi-Fi: NAT there |
| Bridged on Windows | new | needs Npcap; no Wi-Fi |
| Network editor, reservations, VLANs, routed networks | better | Npcap for routed networks on Windows |
| Network diagram and designer | better | |
| Speed of the console | better | |
| Copy and paste, display that follows, time | better | no copy from GNOME on Wayland; the display of Windows does not follow; through a window on ESXi |
| Shared folders | better | on Linux, one folder in a Windows guest; slower on Windows |
| Notices that stay closed | there | |
| Files in and out of guests | better | servers included since 1.3.0; not for containers |
| Easy Install | better | Windows 10, 11 and Server, Ubuntu Server, Debian and Fedora Server only |
| Diagnosis of the network | new | |
| HTTPS sharing apart from web mode | there | |
| Other KVM Studio | better | |
| Sessions listed and ended | new | |
| Accounts and roles for sharing | better | one role for all the VMs of an account |
| Certificates, login limits, request origin checks | there | |
| Passwords in the keyring | new | |
| Activity log | new | |
| Labs: files, library, designer | better | no dependencies beyond the order |
| Scripts in the guests | new | not in containers, nor in the VMs of another KVM Studio |
| Diagnostics, blue screens explained | new | |
| Plugins | new | servers of a plugin have no console |
| Updates from the application | new | not in the Flatpak |
| Tutorials | new | |
| Flatpak | new | not on Flathub; [fewer functions](LIMITATIONS.md#packages) |
| Backups and automatic snapshots, KVM Studio closed too | better | |
| USB | better | UsbDk on Windows; only a disk was tried there |
| PCI and graphics card | new | Linux computers only; no graphics card tested |
| Signed Windows installer | no | needs a certificate |
| APT, DNF and pacman repositories | new | our own, not COPR nor AUR |
