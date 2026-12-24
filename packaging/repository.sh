#!/bin/sh
# Build the signed APT, DNF and pacman repositories that GitHub Pages serves.
#
#   packaging/repository.sh DIST SITE URL
#
# DIST holds the .deb, the .rpm (already signed, see release in ci.yml) and the
# .pkg.tar.zst, SITE is the folder to fill and URL is where it will be served
# from. The signing key is the only secret key of the GnuPG keyring in use. Needs
# apt-utils, createrepo-c, pacman-package-manager, makepkg, libarchive-tools and gpg.
set -eu
dist=$1 site=$2 url=$3

key=$(gpg --batch --list-secret-keys --with-colons | awk -F: '/^fpr/ {print $10; exit}')
test -n "$key" || { echo "no signing key" >&2; exit 1; }
sign() { gpg --batch --yes --local-user "$key" "$@"; }

mkdir -p "$site/apt" "$site/rpm" "$site/arch"
gpg --batch --armor --export "$key" > "$site/kvm-studio.asc"

cp "$dist"/*.deb "$site/apt/"
(
    cd "$site/apt"
    apt-ftparchive packages . > Packages
    gzip -9 -k -n Packages
    apt-ftparchive \
        -o APT::FTPArchive::Release::Origin="KVM Studio" \
        -o APT::FTPArchive::Release::Label="KVM Studio" \
        -o APT::FTPArchive::Release::Architectures=amd64 \
        release . > ../Release
    mv ../Release Release
    sign --clearsign --output InRelease Release
    sign --armor --detach-sign --output Release.gpg Release
)
# One file to add, the key inside: apt trusts it for this repository only.
{
    echo "Types: deb"
    echo "URIs: $url/apt"
    echo "Suites: ./"
    echo "Architectures: amd64"
    echo "Signed-By:"
    sed 's/^$/./; s/^/ /' "$site/kvm-studio.asc"
} > "$site/kvm-studio.sources"

cp "$dist"/*.rpm "$site/rpm/"
createrepo_c --quiet "$site/rpm"
sign --armor --detach-sign --output "$site/rpm/repodata/repomd.xml.asc" "$site/rpm/repodata/repomd.xml"
cat > "$site/kvm-studio.repo" <<EOF
[kvm-studio]
name=KVM Studio
baseurl=$url/rpm
enabled=1
gpgcheck=1
repo_gpgcheck=1
gpgkey=$url/kvm-studio.asc
EOF

cp "$dist"/*.pkg.tar.zst "$site/arch/"
(
    cd "$site/arch"
    for package in *.pkg.tar.zst; do
        sign --detach-sign --output "$package.sig" "$package"
    done
    repo-add --quiet --sign --key "$key" kvm-studio.db.tar.gz ./*.pkg.tar.zst
    # Links for pacman, which a static site does not keep.
    for list in db files; do
        rm -f "kvm-studio.$list" "kvm-studio.$list.sig" "kvm-studio.$list.tar.gz.old"*
        mv "kvm-studio.$list.tar.gz" "kvm-studio.$list"
        mv "kvm-studio.$list.tar.gz.sig" "kvm-studio.$list.sig"
    done
)

cat > "$site/index.html" <<EOF
<!doctype html>
<html lang="en">
<meta charset="utf-8">
<title>KVM Studio packages</title>
<h1>KVM Studio packages</h1>
<p>Signed repositories for Debian, Ubuntu, Fedora and Arch Linux:
<a href="https://github.com/rm-networks/KVM-Studio/blob/main/docs/INSTALL.md">how to add them</a>.</p>
<p>Signing key: <a href="kvm-studio.asc">kvm-studio.asc</a>, fingerprint <code>$key</code></p>
</html>
EOF
