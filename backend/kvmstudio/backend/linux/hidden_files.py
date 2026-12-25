"""Files of a VM that only libvirt may read: its UEFI variables once it ran, its TPM.

libvirt reads and writes them for us, through a storage pool that only lives
for that. The account already has the whole of libvirt: nothing more is given.
"""

from __future__ import annotations

import os
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import libvirt
from lxml import etree


@contextmanager
def _pool(
    c: libvirt.virConnect, folder: Path, *, build: bool = False
) -> Iterator[libvirt.virStoragePool]:
    for known in c.listAllStoragePools(libvirt.VIR_CONNECT_LIST_STORAGE_POOLS_ACTIVE):
        # Two pools never share a folder: virt-manager makes one of each folder it opens.
        if etree.fromstring(known.XMLDesc(0).encode()).findtext("target/path") == str(folder):
            known.refresh(0)
            yield known
            return
    root = etree.Element("pool", type="dir")
    etree.SubElement(root, "name").text = f"kvmstudio-{secrets.token_hex(6)}"
    etree.SubElement(etree.SubElement(root, "target"), "path").text = str(folder)
    flags = libvirt.VIR_STORAGE_POOL_CREATE_WITH_BUILD if build else 0
    pool = c.storagePoolCreateXML(etree.tostring(root).decode(), flags)
    try:
        yield pool
    finally:
        pool.destroy()  # transient: nothing of it stays


def read(c: libvirt.virConnect, path: Path, dest: Path) -> None:
    with _pool(c, path.parent) as pool:
        volume = pool.storageVolLookupByName(path.name)
        stream = c.newStream(0)
        volume.download(stream, 0, 0, 0)
        with dest.open("wb") as out:
            stream.recvAll(lambda _s, data, _o: out.write(data), None)
        stream.finish()


def write(c: libvirt.virConnect, source: Path, path: Path) -> None:
    """A new file, in a folder made if need be; nothing stays of one that failed."""
    size = os.path.getsize(source)
    root = etree.Element("volume")
    etree.SubElement(root, "name").text = path.name
    etree.SubElement(root, "capacity").text = str(size)
    target = etree.SubElement(root, "target")
    etree.SubElement(target, "format", type="raw")
    etree.SubElement(etree.SubElement(target, "permissions"), "mode").text = "0600"
    with _pool(c, path.parent, build=True) as pool:
        volume = pool.createXML(etree.tostring(root).decode(), 0)
        try:
            stream = c.newStream(0)
            volume.upload(stream, 0, size, 0)
            with source.open("rb") as data:
                stream.sendAll(lambda _s, count, _o: data.read(count), None)
            stream.finish()
        except BaseException:
            volume.delete(0)
            raise
