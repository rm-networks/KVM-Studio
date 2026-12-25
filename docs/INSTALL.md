# Installation

This page is about Linux. For Windows, see [WINDOWS.md](WINDOWS.md).

## Package repositories

The simplest way: KVM Studio is then updated with the rest of the system. The
repositories are signed with the key
`B91A 9953 D58F 8A1A CDDB 059F B6CC 78F3 8084 05D8` and hold the latest release.

Debian 13, Ubuntu 26.04 LTS (the file holds the key, trusted for this repository only):

```bash
sudo curl -fsSLo /etc/apt/sources.list.d/kvm-studio.sources https://rm-networks.github.io/KVM-Studio/kvm-studio.sources
```

```bash
sudo apt update && sudo apt install kvm-studio
```

Fedora (dnf shows the fingerprint of the key and asks once):

```bash
sudo curl -fsSLo /etc/yum.repos.d/kvm-studio.repo https://rm-networks.github.io/KVM-Studio/kvm-studio.repo
```

```bash
sudo dnf install kvm-studio
```

Arch Linux:

```bash
curl -fsSL https://rm-networks.github.io/KVM-Studio/kvm-studio.asc | sudo pacman-key --add -
```

```bash
sudo pacman-key --lsign-key B91A9953D58F8A1ACDDB059FB6CC78F3808405D8
```

```bash
printf '\n[kvm-studio]\nServer = https://rm-networks.github.io/KVM-Studio/arch\n' | sudo tee -a /etc/pacman.conf
```

```bash
sudo pacman -Syu kvm-studio
```

To stop using a repository, delete its `kvm-studio.sources` or `kvm-studio.repo` file, or
its section in `/etc/pacman.conf`.

## .rpm package (Fedora)

Each release (tag `vX.Y.Z`) has its .rpm in the GitHub Releases; the CI also
builds a development package on every build (artifact `kvm-studio-rpm`). It
installs or pulls all its dependencies from the Fedora repositories.

Each release also carries a `SHA256SUMS` file. Download it next to the
package and check the package before installing it (the command must print
`OK` for the file you downloaded):

```bash
sha256sum --check --ignore-missing SHA256SUMS
```

```bash
sudo dnf install ./kvm-studio-*.rpm
```

Contents:

| Location | Purpose |
| --- | --- |
| `/opt/kvm-studio` | application, built interface, Python modules missing from the repositories (`vendor/`) |
| `/usr/bin/kvm-studio` | launcher |
| `/usr/bin/kvm-studio-virtiofsd` | starts the service of shared folders with the rights of their owner |
| `/usr/share/applications/kvm-studio.desktop` | applications menu entry |
| `/usr/share/applications/kvm-studio-uninstall.desktop` | "Uninstall KVM Studio" entry |
| `kvmstudio-helper.socket` / `.service` | root helper, started on demand |
| `kvmstudio-forwards.service` | writes the port forwarding table at boot and after nftables or firewalld restart |
| `90-kvm-studio.rules`, `kvmstudio-bridge@.service` | write it again when libvirt creates a `kvmnet` bridge |
| `/usr/share/polkit-1/actions/org.kvmstudio.helper.policy` | helper authorizations |
| `/etc/kvm-studio/helper.toml` | helper settings, libraries declared by the administrator |
| `/var/lib/kvm-studio` | helper state: ISO libraries declared from Preferences, access rights it added |
| `/etc/NetworkManager/conf.d/90-kvm-studio.conf` | hides `kvmnet*`, `ks-*` and `vnet*` from the network applet |
| `/usr/lib/firewalld/services/kvm-studio.xml` | firewall service for sharing on the LAN |

ISO libraries are added in Edit > Preferences > ISO Libraries; the
administrator password is asked once per library (see
[Configuration](CONFIGURATION.md)).

Check that the helper socket is listening:

```bash
systemctl status kvmstudio-helper.socket
```

To uninstall, use the "Uninstall KVM Studio" entry of the applications menu:
it asks what to do with the VMs, the `kvmnet` networks, the access rights given
on the ISO libraries and the settings, then removes the package. The same in a terminal:

```bash
kvm-studio --uninstall
```

A plain `dnf remove` only removes the package files (helper stopped, firewall
service removed from every zone, access rights the helper added taken back);
VMs, networks and settings stay.

### Building the package

It takes [nfpm](https://nfpm.goreleaser.com/) and the built interface.

```bash
cd frontend && npm ci && npm run build && cd ..
```

```bash
python3 packaging/stage.py
```

```bash
VERSION=0.4.0 nfpm package -f packaging/nfpm.yaml -p rpm -t dist/
```

## .deb package (Debian 13, Ubuntu 26.04 LTS)

The same releases carry a .deb (CI artifact `kvm-studio-deb` for development
builds). It pulls its dependencies from the distribution: `libvirt-daemon-system`,
`qemu-system-x86`, `ovmf`, `swtpm-tools`, the Python modules (`python3-fastapi`,
`python3-pyqt6.qtwebengine`...).

```bash
sudo apt install ./kvm-studio_*.deb
```

The files are the same as in the .rpm; QEMU runs as `libvirt-qemu` instead of
`qemu`, which the helper finds by itself. The first-run assistant offers to
give your account access to libvirt, which works at once; later, it is in Help >
Check This Computer. On Ubuntu, ufw is used for the LAN sharing port when
firewalld is not running.

`sudo apt remove kvm-studio` keeps the settings and `/etc/kvm-studio`;
`sudo apt purge kvm-studio` removes them too. VMs and networks stay unless
"Uninstall KVM Studio" was used.

## Arch Linux

The releases also carry a `.pkg.tar.zst`:

```bash
sudo pacman -U ./kvm-studio-*.pkg.tar.zst
```

Arch starts no service by itself: at the first start, Help > Check This Computer, then
Repair, turns libvirt on and gives your account access to it.

The firmware Arch packages holds no Secure Boot keys: untick Secure Boot when you create
a VM.

`sudo pacman -R kvm-studio` removes the package files; VMs, networks and settings stay.

## Flatpak

For the distributions without a package. libvirt and QEMU stay those of the computer: install
them first with its package manager, start libvirt, and add your account to the `libvirt`
group. Then, with the `.flatpak` file of the
[releases page](https://github.com/rm-networks/KVM-Studio/releases):

```bash
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
```

```bash
flatpak install --user ./kvm-studio-*.flatpak
```

A Flatpak cannot bring the root helper: [Limitations](LIMITATIONS.md#packages) lists what is
missing. Two things are then done by hand:

- when the VMs are in your home folder and it is closed to other accounts, QEMU needs the right
  to go through it. KVM Studio shows the command, for instance
  `setfacl -m u:qemu:x ~` (`libvirt-qemu` on Debian and Ubuntu);
- updates: download the new file and install it the same way.

It reads and writes your files, since disks and images can be anywhere, and talks to the libvirt
of the computer: the sandbox does not keep it from your data. To remove it:
`flatpak uninstall --user io.github.rm_networks.KVMStudio`. The VMs and networks stay.

Building it from the sources: [packaging/flatpak/README.md](../packaging/flatpak/README.md).

## System updates

KVM Studio relies on the kernel (KVM modules), QEMU, libvirt, NetworkManager
and the firewall. What to know when they are updated:

- **Kernel.** The KVM modules (`kvm_intel` or `kvm_amd`) belong to the running
  kernel. After a kernel update, restart the computer: once the package
  manager removes the modules of the kernel still running, KVM cannot be
  loaded again until the restart. KVM Studio checks KVM at each start and says
  so ("the KVM modules of the running kernel are no longer installed"), as
  does `kvm-studio --check`, which also shows whether nested virtualization is
  on. Nested virtualization is a module option
  (`options kvm_intel nested=1` in `/etc/modprobe.d/`) and follows the kernel.
- **QEMU.** New VMs get a versioned machine type (`pc-q35-10.2`, never the
  `q35` alias), so their virtual hardware stays the same after a QEMU update;
  Windows does not see new hardware and keeps its activation. Existing VMs
  keep their machine type; change it only on purpose.
- **libvirt, NetworkManager, firewalld, nftables.** The `kvmnet` networks are
  libvirt's own and come back with it; NetworkManager keeps ignoring their
  interfaces after a restart (its `90-kvm-studio.conf` file is read again).
  `systemctl restart nftables` flushes every nftables table, libvirt's
  included: libvirt rebuilds its own when `virtnetworkd` or firewalld
  restarts, and `kvmstudio-forwards.service` writes the `inet kvmstudio`
  table again after nftables and firewalld (reload or restart). libvirt
  leaves that table alone; a udev rule writes it again when a
  `kvmnet` bridge is created. The LAN sharing port is
  opened in firewalld permanently, so a reload keeps it.
- **KVM Studio.** `dnf upgrade` (or `rpm -U`, `apt`, `dpkg -i`) keeps the
  settings (`~/.config/kvm-studio`), the sharing accounts, `helper.toml`, the
  declared ISO libraries, the record of access rights and the port
  forwarding rules (`/var/lib/kvm-studio`); the helper restarts with the new
  code and the forwarding table is written again.

To check a host after updates:

```bash
kvm-studio --check
```

## From the sources (Fedora)

### System packages

Hypervisor and Python bindings from the distribution:

```bash
sudo dnf install libvirt-daemon-kvm qemu-kvm python3-libvirt xorriso
```

Engine of the native window (Qt WebEngine):

```bash
sudo dnf install python3-pyqt6-webengine python3-QtPy
```

Node.js, only to build the interface:

```bash
sudo dnf install nodejs24 nodejs24-bin nodejs24-npm nodejs24-npm-bin
```

The account must be in the `libvirt` group (log out and back in after adding
it):

```bash
sudo usermod -aG libvirt "$USER"
```

### Backend

`--system-site-packages` lets the venv see `python3-libvirt` and PyQt6,
installed by dnf.

```bash
python3 -m venv --system-site-packages .venv
```

```bash
source .venv/bin/activate
```

```bash
pip install -e "backend[dev]"
```

### Interface

```bash
cd frontend && npm ci && npm run build && cd ..
```

The backend then serves `frontend/dist` by itself.

### Starting

Native window:

```bash
kvm-studio
```

Browser (link with the token printed in the terminal, opened automatically):

```bash
kvm-studio --mode web
```

Check the configuration and the host:

```bash
kvm-studio --check
```

### Launcher icon (optional)

On Wayland, KDE takes the window icon from the `kvm-studio.desktop` menu entry.
The package installs it; from the sources, it can be installed for one account:

```bash
python3 packaging/stage.py && cp -r packaging/desktop/icons ~/.local/share/ && cp build/stage/files/desktop/kvm-studio.desktop ~/.local/share/applications/
```

## Development

Two terminals. The first one runs the API, which restarts on every change to
the Python code and prints a link containing the token:

```bash
kvm-studio --mode web --reload
```

The second one runs Vite, which reloads the interface on every change:

```bash
cd frontend && npm run dev
```

Open `http://127.0.0.1:5173/#token=...` with the token printed by the first
terminal.

After a change to the API, regenerate the TypeScript client (venv active):

```bash
cd frontend && npm run gen:api
```

### Translations

English is the source language. Every visible string lives in
`frontend/src/i18n/en.json` and `fr.json` (interface), and in
`backend/kvmstudio/locale/en.json` and `fr.json` (command line, tray icon). The
product name is never written in them: messages use `{{app}}` (interface) or
`{app}` (backend), filled from `APP_NAME` in `backend/kvmstudio/__init__.py`.
Tests fail when a key exists in one language only, or when a visible string is
written in the code.

### Quality checks

```bash
ruff check . && ruff format --check . && mypy && pytest
```

```bash
cd frontend && npm run lint && npm test
```

Integration tests with a real QEMU (console and UTF-8 clipboard). They start a
temporary diskless VM in `qemu:///session`, which goes away at the end of the
test:

```bash
KVMSTUDIO_QEMU_TESTS=1 pytest tests/backend/test_qemu_clipboard.py tests/backend/test_qemu_console.py
```

## Security of the internal server

In both modes, the server only listens on 127.0.0.1. Each start generates a
token; any API request without it is refused (401). The window receives it in
the URL fragment (`#token=...`), which is never sent to the server nor written
to its logs. A browser is opened with a single-use code valid a few seconds
instead, traded at once for the token, since a browser's command line can be
read by every account of the computer. The link printed in the terminal in web
mode carries such a code too, valid two minutes and usable once; the tray
icon's Copy the Address gives a new one. Connections made by another account of
the computer are refused (403), token or not; see
[Architecture](ARCHITECTURE.md).

With LAN sharing, guests connect over HTTPS with a self-signed certificate,
valid two years, that names the computer's addresses. It is made again before
it expires and when those addresses change: guests then compare the new
fingerprint, shown in Edit > Preferences > Interface, with the one their
browser shows, once. Version 1.1.2 replaces the certificate made by earlier
versions in the same way.
