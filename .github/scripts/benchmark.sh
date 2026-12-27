#!/bin/bash
# Install KVM Studio on this runner and measure its VMs, a Windows Server included.
set -euo pipefail

windows="https://go.microsoft.com/fwlink/?linkid=2293312&clcid=0x409&culture=en-us&country=us"
virtio=https://fedorapeople.org/groups/virt/virtio-win/direct-downloads/stable-virtio/virtio-win.iso
folder=$HOME/bench
mkdir "$folder"
curl -fsSL --retry 3 -o "$folder/virtio-win.iso" "$virtio"
curl -fsSL --retry 3 -o "$folder/windows.iso" "$windows"

measure() {
    "$1" tools/benchmark.py --folder "$folder" --fio "$2" --sevenzip "$3" \
        --windows-iso "$folder/windows.iso" --virtio-iso "$folder/virtio-win.iso"
}

if [ "${RUNNER_OS:-}" = Windows ]; then
    curl -fsSLO https://github.com/axboe/fio/releases/download/fio-3.43/fio-3.43-x64.msi
    powershell -NoProfile -Command '
        Start-Process msiexec "/i fio-3.43-x64.msi /qn" -Wait
        $setup = (Get-ChildItem new\*-setup.exe).FullName
        Start-Process $setup "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/TASKS=" -Wait
        (Get-CimInstance Win32_Processor)[0].Name'
    folder=$(cygpath -w "$folder")
    measure "$PROGRAMFILES/KVM Studio/python/python.exe" "$PROGRAMFILES/fio/fio.exe" \
        "$PROGRAMFILES/7-Zip/7z.exe"
else
    sudo apt-get update -q
    sudo apt-get install -yq ./new/*.deb fio 7zip > /dev/null
    sudo usermod -aG libvirt,kvm "$USER"
    sudo systemctl start libvirtd
    # QEMU runs under its own account: it must reach the images.
    chmod o+x "$HOME" "$folder"
    lscpu | grep "Model name"
    export -f measure
    export folder PYTHONPATH=/opt/kvm-studio/lib:/opt/kvm-studio/vendor PYTHONDONTWRITEBYTECODE=1
    # A new session, for the groups.
    sudo -u "$USER" --preserve-env bash -c "measure /usr/bin/python3 fio 7z"
fi
