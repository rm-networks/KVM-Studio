# Security policy

## Supported versions

Only the latest release receives security fixes. Please update before
reporting, and check that the problem is still there.

| Version | Supported |
| --- | --- |
| Latest release | Yes |
| Older releases | No |

## Reporting a vulnerability

Please do not open a public issue for a security problem. Report it
privately through GitHub: on the repository page, open the **Security** tab,
then **Report a vulnerability**. Only the maintainers see the report.

A useful report includes:

- the KVM Studio version, the distribution and its version, and the
  interface mode (window, web, LAN sharing);
- what an attacker needs beforehand (a local account, the password of a sharing account,
  access to the local network, a VM they control...);
- the steps to reproduce, with the smallest setup that shows the problem;
- what happens, and what you expected instead;
- logs or screenshots if they help, with personal data removed.

This is a project maintained in spare time: reports are read and answered
as soon as possible, without a guaranteed delay. You will be told whether
the report is accepted, and credited in the release notes if you wish.
Please keep the details private until a fixed release is published.

## How a security problem is fixed

1. The report is answered on GitHub, in private, and the problem reproduced.
2. The fix gets a test that fails without it. Attacks on the root helper have their own
   tests, in [tests/helper](tests/helper).
3. A version is released with the fix alone when it is serious, with the next one otherwise.
   Its notes open with a **Security** section: who is concerned, what could happen, and
   what to do until the update.
4. An advisory is published on GitHub with the versions concerned, and a CVE identifier when
   there is reason to ask for one.

KVM Studio looks for a newer version at its start, unless Preferences say no. When one of the
versions since yours has a Security section, the window says that the update fixes security
problems, even if a later version has none. Nothing is installed by itself: on Linux the
package manager does it, on Windows the setup, each time after your answer.

What KVM Studio relies on is updated apart. On Linux, QEMU, libvirt and the Python modules are
those of your system. On Windows and in the Flatpak they come with KVM Studio: a serious
problem in QEMU, OpenSSL or Python is a reason for a new version.

Every file of a release is built by the CI from the public sources. `SHA256SUMS` and
`gh attestation verify` tell a file that is not ours, and the repositories are signed:
see [docs/RELEASES.md](docs/RELEASES.md).

## Security model in short

- The only component running as root is `kvmstudio-helper`, a systemd
  service on a Unix socket. It offers a short list of named operations, each
  one authorized by polkit for the calling process, with strictly checked
  parameters; there is no generic command execution.
- The application itself runs as the user and drives `qemu:///system`
  through libvirt, which requires membership of the `libvirt` group.
- Its internal web server listens on 127.0.0.1 only, requires a per-session
  token, and refuses connections made by other accounts of the computer.
- With LAN sharing turned on, a second listener serves HTTPS on the local
  network to accounts protected by a password. They manage virtual machines, or
  only look at them, but never the host: preferences, the network
  editor, ISO access rights, USB and PCI devices, shared folders, imports and host files outside the
  VM library are refused on every route.
- KVM Studio never writes the password of a server, or the secret of a token, in
  its own files. On request, it hands it to the keyring of the system. Nothing
  is sent to a server before its certificate, or its SSH key, is known or
  accepted by the user.
- A folder shared with a VM is served with the rights of its owner, never those of
  root. A PCI device given to a VM is under the control of that VM: give one only to a
  system you trust.
- A disk that comes from elsewhere (import, server, other KVM Studio) is checked
  before QEMU opens it: an image that refers to another file is refused.
- The members of the `libvirt` group control QEMU, and through it files of the
  whole computer: being in that group amounts to being an administrator. Only
  add accounts you would trust with `sudo`.

- On Windows nothing of KVM Studio runs as administrator once installed; only
  turning the hypervisor of Windows on asks for one. QEMU runs as the user and
  is reached through local sockets in the user's own folder. Paths to other
  computers are refused, and the LAN guest is held to the same rules.

Details are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
