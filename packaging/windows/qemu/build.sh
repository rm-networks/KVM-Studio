#!/bin/bash
# Build the QEMU of the Windows version, on Fedora, with its cross compiler.
#
#   packaging/windows/qemu/build.sh <output folder>
#
# QEMU for Windows has no TPM: it leaves it to swtpm, which needs Unix sockets
# that pass file descriptors. Here libtpms, the library under swtpm, runs inside
# QEMU (qemu-tpm-libtpms.patch). The firmware for Secure Boot is the one of
# Fedora that leaves the UEFI variables to QEMU: Windows offers QEMU no
# System Management Mode, where the usual one guards them.
# qemu-whpx-unaligned.patch lets the memory of the TPM, smaller than a page, live
# with the hypervisor of Windows. qemu-whpx-snapshot.patch lets a stopped machine be
# saved with its memory: QEMU refuses, because it does not keep all of its state.
# qemu-usb-usbdk.patch takes the USB devices of the host through UsbDk, a driver that
# lends any of them without replacing its own. qemu-slirp-hub.patch keeps the gateway of a
# network out of what its VMs say to one another. qemu-hub-vlans.patch gives VLANs to the
# ports of the switch that joins the VMs. slirp-dhcp.patch takes the reservations, the
# range and the gateway of the DHCP server from a file. qemu-socket-hangup.patch tells QEMU
# at once that a program has left one of its sockets: the shared folders start again on a new
# connection when the guest leaves their channel, and what it said first was lost.
#
# The sources are checked against the hashes below: those of the tar files, as
# the forges do not always compress them the same way. Needs the packages of
# "packages", which it installs when run as root in a container.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
out=$(mkdir -p "$1" && cd "$1" && pwd)
work=${KVMSTUDIO_QEMU_WORK:-$(mktemp -d)}
host=x86_64-w64-mingw32
root=/usr/$host/sys-root/mingw

QEMU=11.2.0
QEMU_SHA256=a0616579f67173f97b78285cef2f9b7e7fa5b82073c5c1b41ba4213d21b0d000
LIBTPMS=0.10.2
LIBTPMS_SHA256=db603bac7cae8c960df09b14603afc965bd1885d03e3bae40a70c7981bb886e4
SLIRP=4.9.1
SLIRP_SHA256=e516c70c0dfe28597e23de2851d365c63e0930fcda2e514dfa5a36445c303c62

if [ "$(id -u)" = 0 ]; then
    grep -v '^#' "$here/packages" | xargs dnf -y -q install --setopt=install_weak_deps=False
fi

plain() {
    gzip -dc "$1" 2>/dev/null || bzip2 -dc "$1" 2>/dev/null || xz -T0 -dc "$1"
}

fetch() { # url sha256 folder
    local archive=$work/${3}.archive
    [ -d "$work/$3" ] && return
    curl -fsSL --retry 3 -o "$archive" "$1"
    plain "$archive" > "$archive.tar"
    echo "$2  $archive.tar" | sha256sum -c --quiet
    mkdir "$work/$3.tmp"
    tar -xf "$archive.tar" -C "$work/$3.tmp" --strip-components=1
    rm "$archive" "$archive.tar"
    mv "$work/$3.tmp" "$work/$3"
}

mkdir -p "$work"
fetch "https://gitlab.freedesktop.org/slirp/libslirp/-/archive/v$SLIRP/libslirp-v$SLIRP.tar.gz" $SLIRP_SHA256 slirp
fetch "https://github.com/stefanberger/libtpms/archive/refs/tags/v$LIBTPMS.tar.gz" $LIBTPMS_SHA256 libtpms
fetch "https://download.qemu.org/qemu-$QEMU.tar.xz" $QEMU_SHA256 qemu

# The user mode network of the NAT and host-only networks.
cd "$work/slirp"
[ -d build ] || patch -p1 < "$here/slirp-dhcp.patch"
[ -d build ] || meson setup build --cross-file /usr/share/mingw/toolchain-mingw64.meson \
    --prefix "$root" --libdir lib --buildtype release -Ddefault_library=static
ninja -C build install
# Its header has to be told; pkg-config does not say it.
sed -i 's/^Cflags: /&-DLIBSLIRP_STATIC /' "$root/lib/pkgconfig/slirp.pc"

cd "$work/libtpms"
if [ ! -f Makefile ]; then
    patch -p1 < "$here/libtpms-windows.patch"
    autoreconf -fi
    # -Wno: the C library of Windows has its own idea of %zu, not the one used here.
    MINGW64_CFLAGS="-O2 -I$here/compat -include $here/compat/compat.h \
        -Wno-error=format= -Wno-error=format-extra-args $(mingw64-pkg-config --cflags glib-2.0)" \
        mingw64-configure --with-openssl --with-tpm2 --without-tpm1 --enable-static --disable-shared
fi
make -j"$(nproc)" -C src
make -C src install
make -C include install
make install-pkgconfigDATA
# A static library names what it needs only to those who ask.
sed -i 's/^Libs: .*/& -lcrypto/' "$root/lib/pkgconfig/libtpms.pc"

cd "$work/qemu"
if [ ! -d build ]; then
    patch -p1 < "$here/qemu-tpm-libtpms.patch"
    patch -p1 < "$here/qemu-whpx-unaligned.patch"
    patch -p1 < "$here/qemu-whpx-snapshot.patch"
    patch -p1 < "$here/qemu-usb-usbdk.patch"
    patch -p1 < "$here/qemu-slirp-hub.patch"
    patch -p1 < "$here/qemu-hub-vlans.patch"
    patch -p1 < "$here/qemu-socket-hangup.patch"
    mkdir build
fi
cd build
[ -f build.ninja ] || PKG_CONFIG_LIBDIR=$root/lib/pkgconfig:$root/share/pkgconfig ../configure \
    --cross-prefix=$host- --target-list=x86_64-softmmu --without-default-features \
    --enable-system --enable-tools --enable-tcg --enable-whpx --enable-tpm --enable-slirp \
    --enable-hmp --enable-coroutine-pool --enable-libusb \
    --enable-vnc --enable-png --enable-vnc-jpeg --enable-spice-protocol \
    --enable-pixman --enable-gnutls --enable-zstd --enable-bzip2 \
    --enable-vdi --enable-vmdk --enable-vhdx --enable-vpc --enable-dmg --enable-qcow1 \
    --disable-docs --disable-debug-info --disable-werror --with-pkgversion="KVM Studio"
ninja qemu-system-x86_64.exe qemu-img.exe

mkdir -p "$out/share/keymaps"
cp qemu-system-x86_64.exe qemu-img.exe "$out"
$host-strip "$out"/*.exe
cp ../COPYING ../COPYING.LIB "$out"
cp "$work/libtpms/LICENSE" "$out/COPYING.libtpms"
cp "$work/slirp/COPYRIGHT" "$out/COPYING.libslirp"

# The libraries it loads, and those they load.
todo=("$out/qemu-system-x86_64.exe" "$out/qemu-img.exe")
while [ ${#todo[@]} -gt 0 ]; do
    file=${todo[0]} todo=("${todo[@]:1}")
    for name in $($host-objdump -p "$file" | sed -n 's/.*DLL Name: //p'); do
        if [ -f "$root/bin/$name" ] && [ ! -f "$out/$name" ]; then
            cp "$root/bin/$name" "$out"
            todo+=("$out/$name")
        fi
    done
done

cd ../pc-bios
cp bios-256k.bin kvmvapic.bin linuxboot_dma.bin efi-{e1000,e1000e,rtl8139,virtio,vmxnet3}.rom \
    vgabios-{bochs-display,ramfb,stdvga,virtio}.bin edk2-licenses.txt "$out/share"
bzip2 -dc edk2-x86_64-code.fd.bz2 > "$out/share/edk2-x86_64-code.fd"
find keymaps -type f ! -name meson.build -exec cp {} "$out/share/keymaps" \;

ovmf=/usr/share/edk2/ovmf
cp $ovmf/OVMF.qemuvars.fd "$out/share/edk2-x86_64-secure-vars.fd"
cp $ovmf/vars.secboot.json "$out/share/edk2-x86_64-secure-vars.json"
cat /usr/share/licenses/edk2-ovmf/* > "$out/share/edk2-secure-licenses.txt"

# Where each library comes from, for whoever wants its source.
for file in "$out"/*.dll; do rpm -qf --qf '%{sourcerpm}\n' "$root/bin/$(basename "$file")"; done |
    sort -u > "$out/libraries.txt"
rpm -q --qf '%{sourcerpm}\n' edk2-ovmf >> "$out/libraries.txt"
