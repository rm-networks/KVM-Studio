# Flatpak

The window and its tools, for the libvirt of the computer. What it cannot do:
[Limitations](../../docs/LIMITATIONS.md#packages).

Build and install, from the root of the repository:

```bash
(cd frontend && npm ci && npm run build)
```

```bash
flatpak-builder --user --install-deps-from=flathub --force-clean --install build/flatpak packaging/flatpak/io.github.rm_networks.KVMStudio.yml
```

Test it: every disk format, exports, imports and backups, with the tools of the Flatpak and the
libvirt of the computer. The VMs it makes are named `First` and `Back`, never start, and go at the end:

```bash
pip install --target build/tests pytest httpx && packaging/flatpak/test.sh build/tests
```

Its `qemu-img` only knows the disk formats asked for in the manifest. A format that KVM Studio
starts to use is to be added there.

`python-packages.json` lists the Python packages by address and hash. After a change of
`requirements.in`, or of the Python version of the runtime, write it again:

```bash
python3 packaging/flatpak/python_sources.py 3.13
```

The release workflow builds the `.flatpak` file from the same manifest.
