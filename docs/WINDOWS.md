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
   "More info" then "Run anyway".
4. Keep "Turn on the hypervisor of Windows" ticked, and restart when asked.

Without the hypervisor, VMs run in emulation: they work, but very slowly. The
first-run assistant says whether it is active and can turn it on later. If it
stays inactive after a restart, turn on Intel VT-x or AMD-V in the firmware
settings of the computer.

An update is the new installer run over the old one. Shut the VMs down and
close KVM Studio first: the installer refuses to replace programs in use.

## What differs from Linux

| | On Windows |
| --- | --- |
| Secure Boot and TPM 2.0 | Not available. The Windows 11 installer stops on this, unless the image was prepared to do without. Windows 10, Windows Server and Linux are not concerned. |
| Snapshots | Of a VM that is off: disks, UEFI variables and settings. The memory is not saved. |
| Suspending VMs on close | Not available: they keep running, or are shut down. |
| USB devices of the host | Not available. |
| Bridged networks | Not available, see below. |
| Networks | NAT and host-only, with DHCP and port forwarding. The addresses of the gateway and of the host are not chosen, and no network card is added to Windows. |
| Host-only networks | Between VMs only: Windows itself is not on them. |
| Proxmox VE | Copying a VM from a Proxmox VE server, to this computer or to another server, is not available. The rest works, copies from ESXi and from another KVM Studio included. |
| Backups | Of a VM that is off. |
| Automatic snapshots | Not available: they hold the memory of a running VM. |
| Uninstall | See below. |

VMs keep running when KVM Studio closes. Signing out of Windows or shutting it
down cuts them like a power failure: shut them down first. A VM set to start
automatically starts when you sign in, not when the computer starts.

## Networks

A network is a QEMU process that joins the cards of its VMs. On a NAT network,
that process also gives them addresses and reaches the outside in your name:

- the first address of the network is the gateway and the DNS server;
- through the gateway, a VM reaches the services listening on this computer,
  including those on 127.0.0.1. Put a VM you do not trust on a host-only
  network;
- ping to the outside may not answer, even when TCP and UDP work.

A forwarded port on 127.0.0.1 needs nothing more. On any other address, Windows
asks once whether QEMU may pass its firewall.

### Why no bridged network

It takes a driver between the card of the computer and the VMs. The known ones are
either tied to another product, or not signed for current Windows versions, or have
to join the main card in a bridge, which cuts the network of the computer when it
goes wrong. None can be installed, updated and removed safely by KVM Studio today. To
reach a VM from the local network, forward a port on `0.0.0.0`.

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

With Python 3.14, Node.js and Inno Setup 7 on Windows:

```powershell
cd frontend; npm ci; npm run build; cd ..
python packaging\windows\build.py --installer
```

The script downloads CPython, QEMU and the Python packages, checks each one
against a pinned SHA-256, and writes the installer in `dist`. The CI does the
same, then runs the tests against real QEMU processes, installs the result,
opens the window, creates and starts a VM, and uninstalls.
