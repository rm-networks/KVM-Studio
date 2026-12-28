#!/bin/bash
# benchmark.sh linux|windows: install KVM Studio on this runner and measure VMs of that kind.
set -euo pipefail

windows="https://go.microsoft.com/fwlink/?linkid=2293312&clcid=0x409&culture=en-us&country=us"
virtio=https://fedorapeople.org/groups/virt/virtio-win/direct-downloads/stable-virtio/virtio-win.iso
folder=$HOME/bench
mkdir "$folder"
guest=()
if [ "$1" = windows ]; then
    curl -fsSL --retry 3 -o "$folder/virtio-win.iso" "$virtio"
    curl -fsSL --retry 3 -o "$folder/windows.iso" "$windows"
    guest=(--windows-iso "$folder/windows.iso" --virtio-iso "$folder/virtio-win.iso")
fi
df -h "$folder"

if [ "${RUNNER_OS:-}" = Windows ]; then
    curl -fsSLO https://github.com/axboe/fio/releases/download/fio-3.43/fio-3.43-x64.msi
    powershell -NoProfile -Command '
        Start-Process msiexec "/i fio-3.43-x64.msi /qn" -Wait
        $setup = (Get-ChildItem new\*-setup.exe).FullName
        Start-Process $setup "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/TASKS=" -Wait
        (Get-CimInstance Win32_Processor)[0].Name'
    folder=$(cygpath -w "$folder")
    python=("$PROGRAMFILES/KVM Studio/python/python.exe")
    tools=(--fio "$PROGRAMFILES/fio/fio.exe" --sevenzip "$PROGRAMFILES/7-Zip/7z.exe")
else
    sudo apt-get update -q
    sudo apt-get install -yq ./new/*.deb fio 7zip > /dev/null
    sudo usermod -aG libvirt,kvm "$USER"
    sudo systemctl start libvirtd
    # QEMU runs under its own account: it must reach the images.
    chmod o+x "$HOME" "$folder"
    # Nobody is there to type a password for the folder of the images.
    sudo tee /etc/polkit-1/rules.d/50-benchmark.rules > /dev/null << 'RULE'
polkit.addRule(function(action, subject) {
    if (action.id.indexOf("org.kvmstudio.helper.") == 0) return polkit.Result.YES;
});
RULE
    lscpu | grep "Model name"
    # A new session, for the groups.
    python=(sudo -u "$USER" env HOME="$HOME" PYTHONDONTWRITEBYTECODE=1
        PYTHONPATH=/opt/kvm-studio/lib:/opt/kvm-studio/vendor /usr/bin/python3)
    tools=()
fi
"${python[@]}" tools/benchmark.py --folder "$folder" "${tools[@]}" "${guest[@]}"
