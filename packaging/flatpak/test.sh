#!/bin/sh
# Runs the tests of the disks with the installed Flatpak and the libvirt of this computer.
# Usage, from the root of the repository: packaging/flatpak/test.sh FOLDER
# FOLDER: where pytest and httpx are (pip install --target FOLDER pytest httpx).
set -eu
tools=$(realpath "$1")
# Left out: a VM with a TPM, which only the test driver takes without its files, a disk on
# a port, as on Windows, and the end of a copy, which comes with that of the Flatpak.
exec flatpak run --filesystem="$PWD" --filesystem="$tools" --env=TOOLS="$tools" \
  --env=KVMSTUDIO_TEST_URI=qemu:///system --env=PYTHONDONTWRITEBYTECODE=1 \
  --command=sh io.github.rm_networks.KVMStudio -c '
    cd "$1" && command -v qemu-img qemu-nbd &&
    export PYTHONPATH="/app/lib/kvm-studio:$(echo /app/lib/python3*/site-packages):$TOOLS" &&
    exec python3 -m pytest -p no:cacheprovider --basetemp=build/flatpak-tests -rs \
      tests/backend/test_import.py tests/backend/test_esxi_copies.py \
      tests/backend/test_follow.py tests/backend/test_resume.py \
      -k "not comes_back_with_its_addresses and not on_a_port and not go_on_without_us"' sh "$PWD"
