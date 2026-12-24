#!/bin/sh
# KVM Studio guest tools for Linux: qemu-guest-agent (lets KVM Studio see the
# guest) and spice-vdagent (copy and paste with the host), with the program
# that takes its place in a Wayland session.
set -e

if [ "$(id -u)" -ne 0 ]; then
    if command -v sudo >/dev/null 2>&1; then
        exec sudo sh "$0" "$@"
    elif command -v pkexec >/dev/null 2>&1; then
        exec pkexec sh "$0" "$@"
    fi
    echo "Root password:"
    exec su root -c "sh '$0'"
fi

here=$(dirname "$0")
packages="qemu-guest-agent spice-vdagent"
# Without them, copy and paste works as before.
wayland="wl-clipboard python3"
if command -v apt-get >/dev/null 2>&1; then
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y $packages
    DEBIAN_FRONTEND=noninteractive apt-get install -y $wayland || true
elif command -v dnf >/dev/null 2>&1; then
    dnf install -y $packages
    dnf install -y $wayland || true
elif command -v zypper >/dev/null 2>&1; then
    zypper --non-interactive install $packages
    zypper --non-interactive install $wayland || true
elif command -v pacman >/dev/null 2>&1; then
    pacman -S --needed --noconfirm $packages
    pacman -S --needed --noconfirm wl-clipboard python || true
else
    echo "No supported package manager found (apt, dnf, zypper, pacman)." >&2
    exit 1
fi

if command -v wl-paste >/dev/null 2>&1 && command -v python3 >/dev/null 2>&1; then
    install -D -m 755 "$here/kvm-studio-clipboard" /usr/local/bin/kvm-studio-clipboard
    install -D -m 644 "$here/kvm-studio-clipboard.desktop" \
        /etc/xdg/autostart/kvm-studio-clipboard.desktop
fi

if command -v systemctl >/dev/null 2>&1; then
    # On Debian the agent unit is static: started, not enabled.
    systemctl enable --now qemu-guest-agent 2>/dev/null || systemctl start qemu-guest-agent || true
    systemctl enable --now spice-vdagentd.socket 2>/dev/null \
        || systemctl enable --now spice-vdagentd 2>/dev/null || true
fi

echo
echo "Guest tools installed. Sign out and back in for copy and paste to work."
