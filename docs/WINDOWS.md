# KVM Studio on Windows

KVM Studio runs on 64-bit Windows 10 (version 1903 or later) and Windows 11.
The interface and the library are the same as on Linux. There is no libvirt
underneath: KVM Studio starts QEMU itself, with the hypervisor of Windows.

Everything needed is in the installer (QEMU and Python included). No driver
and no service is installed.

## Installing

1. Download `kvm-studio-<version>-x64-setup.exe` and `SHA256SUMS` from the
   [releases page](https://github.com/rm-networks/KVM-Studio/releases).
2. Check the installer in PowerShell; the value must be the one in
   `SHA256SUMS`:

   ```powershell
   Get-FileHash .\kvm-studio-*-x64-setup.exe
   ```

3. Run it. It asks for an administrator, because it writes to Program Files.
   The installer is not signed: SmartScreen shows a warning, with
   "More info" then "Run anyway". With the GitHub command line, this says whether the
   file was built by the CI of this repository:

   ```powershell
   gh attestation verify .\kvm-studio-<version>-x64-setup.exe --repo rm-networks/KVM-Studio
   ```

4. Keep "Turn on the hypervisor of Windows" ticked, and restart when asked.

Without the hypervisor, VMs run in emulation: they work, but very slowly. The
first-run assistant says whether it is active and can turn it on later. If it
stays inactive after a restart, turn on Intel VT-x or AMD-V in the firmware
settings of the computer.

The installer sees a KVM Studio already there and asks what to do: upgrade it, repair it
when both are the same version, or uninstall it. VMs and settings are kept in every case.
The installer closes KVM Studio by itself, and Help > Check for Updates opens it again
once updated. VMs that run have to be shut down, since QEMU is replaced too. An update
from KVM Studio offers to do it; a setup started by hand stops and says so. In web mode
there is no window to close: end KVM Studio first.

## What differs from Linux

| | On Windows |
| --- | --- |
| Snapshots | Like on Linux, with the memory of a running VM. The VM is stopped while its memory is written, and its USB devices have to be disconnected first. |
| Suspending VMs on close | Not available: they keep running, or are shut down. |
| USB devices of the host | With UsbDk, [see below](#usb-devices). |
| PCI devices, shared folders | Not available. |
| Bridged networks | With Npcap, see below. |
| Other networks | NAT and host-only, with DHCP and port forwarding. No network card is added to Windows. |
| Host-only networks | Between VMs only: Windows itself is not on them. |
| Proxmox VE | Copying a VM from a Proxmox VE server, to this computer or to another server, is not available. The rest works, copies from ESXi and from another KVM Studio included. |
| Uninstall | See below. |

VMs keep running when KVM Studio closes. Signing out of Windows or shutting it
down cuts them like a power failure: shut them down first. A VM set to start
automatically starts when you sign in, not when the computer starts.

## TPM and Secure Boot

A VM made for Windows 11 has both, like on Linux; Settings > Options > Firmware and boot
changes them while the VM is off. The TPM is emulated inside QEMU: no TPM of this computer
is used. Its state is one file next to the disks, `<name>_TPM.bin`, which protects the
BitLocker key of the guest: keep it with them, and as private as they are.

## Snapshots of a running VM

The hypervisor of Windows does not tell which memory a VM changes, so the VM stands still
until all of it is written: a few seconds for each gigabyte in use, depending on the disk.
Its clock goes on from the moment of the snapshot when you go back to it.

Such a snapshot goes with the hypervisor it was taken with. It cannot be opened once the
hypervisor of Windows is turned off, nor on another computer; the snapshots of a VM that is
off can. A guest is refused while virtual machines run inside it: see below.

## Virtual machines inside a VM

VM settings > Options > "Virtual machines inside this one" shows the guest the virtualization
of the CPU, for Hyper-V, WSL 2 or KVM in it. It is off for a new Windows, on for the
others and for the VMs made before 1.3.1.

A Windows 11 that sees it starts a hypervisor by itself, to protect its kernel (Core
isolation). It is then slower, and no snapshot can keep its memory while it runs. Untick the
option to get these snapshots: Windows only loses that protection.

## USB devices

Windows lends no USB device to a program. [UsbDk](https://github.com/daynix/UsbDk/releases/latest),
a free driver KVM Studio does not include, does:

1. VM > Removable Devices > Install UsbDk opens its page. Download the `x64.msi` file, run it, and restart
   Windows if it asks.
2. VM > Removable Devices then lists the devices. Tick one: Windows no longer sees it, the
   running VM does.
3. Tick it again, or stop the VM, and Windows has it back.

A drive that Windows shows (`E:`) is closed properly first. When a program still uses one of its
files, the device stays with Windows and the window says so. A network card this computer is
connected through is refused.

## Networks

A network is a QEMU process that joins the cards of its VMs. On a NAT network,
that process also gives them addresses and reaches the outside in your name:

- the host IP address of the network is the gateway and the DNS server. It is the first
  of the subnet unless you choose another in the Virtual Network Editor;
- through the gateway, a VM reaches the services listening on this computer,
  including those on 127.0.0.1. Put a VM you do not trust on a host-only
  network;
- ping to the outside may not answer, even when TCP and UDP work.

A forwarded port on 127.0.0.1 needs nothing more. On any other address, Windows
asks once whether QEMU may pass its firewall.

### Bridged networks

The VMs of a bridged network are on the same network as this computer. Windows lets no
program do that alone: it takes [Npcap](https://npcap.com), a free driver signed by
Microsoft, which KVM Studio neither ships nor installs.

1. Install Npcap with its default options. "Restrict Npcap driver's access to
   Administrators only" has to stay unticked.
2. In the Virtual Network Editor, Add Bridged asks for a wired card. With Npcap there
   before the first start of KVM Studio, the assistant makes `kvmnet0` by itself.

The card keeps its address and its settings, and no bridge is made in Windows: removing
the network or KVM Studio leaves nothing to put back. As on Linux, a VM and this
computer do not reach each other through that network, and Wi-Fi cards are not offered.

With Npcap open to every account, any program you run can read and send frames on the
network. If that matters on this computer, forward a port on `0.0.0.0` instead.

## Backups while KVM Studio is closed

With a backup or a snapshot scheduled, KVM Studio adds a task named "KVM Studio" to the
Task Scheduler. It starts every fifteen minutes in your session, without a window, does
what is due and ends. The task goes with the last schedule, or with the program.

## Files

| | |
| --- | --- |
| Configuration | `%APPDATA%\kvm-studio\config.toml` |
| VMs and networks (their definition) | `%LOCALAPPDATA%\kvm-studio` |
| Disks | the location chosen at first run |
| Program | `C:\Program Files\KVM Studio` |

From a terminal, `"C:\Program Files\KVM Studio\kvm-studio.cmd" --check` checks
the computer and the configuration.

## Removing

Settings > Apps > KVM Studio removes the program and keeps the VMs and the
settings. To delete those too, open "Erase the data of KVM Studio" in the
Start menu first: it lists the files and asks before deleting anything.

The hypervisor of Windows is left on, because other programs may use it. It is
"Windows Hypervisor Platform" in "Turn Windows features on or off".

## Building the installer

QEMU first, on Fedora 44 or in a container of it: no QEMU for Windows has a TPM, so KVM
Studio builds its own from the official sources, with the small changes kept in
`packaging/windows/qemu`. It takes about twenty minutes on eight threads.

```bash
podman run --rm --security-opt label=disable -v "$PWD":/src -w /src \
    registry.fedoraproject.org/fedora:44 packaging/windows/qemu/build.sh build/qemu
```

Then, with that `build/qemu` folder, Python 3.14, Node.js and Inno Setup 7 on Windows:

```powershell
cd frontend; npm ci; npm run build; cd ..
python packaging\windows\build.py --installer
```

The script downloads CPython and the Python packages, checks each one
against a pinned SHA-256, and writes the installer in `dist`. The CI does the
same, then runs the tests against real QEMU processes, installs the result,
opens the window, creates and starts a VM, and uninstalls.
