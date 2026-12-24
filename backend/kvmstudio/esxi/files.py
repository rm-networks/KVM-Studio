"""Files and disks in the datastores of an ESXi server, named "[datastore] folder/name"."""

from __future__ import annotations

from collections.abc import Callable

from .client import DATACENTER, EsxiClient, el, ref

_FILES = ("FileManager", "ha-nfc-file-manager")
_DISKS = ("VirtualDiskManager", "ha-vdiskmanager")
_WHERE = ref("datacenter", ("Datacenter", DATACENTER))


def make_folder(client: EsxiClient, path: str) -> None:
    client.call("MakeDirectory", _FILES, el("name", path), _WHERE)


def delete(client: EsxiClient, path: str) -> None:
    """A file, or a folder with what is in it."""
    client.run("DeleteDatastoreFile_Task", _FILES, el("name", path), _WHERE)


def copy_disk(client: EsxiClient, source: str, dest: str, tick: Callable[[], None]) -> None:
    """A thin disk made of another one, whatever its pieces; tick may raise to give up."""
    client.run(
        "CopyVirtualDisk_Task",
        _DISKS,
        el("sourceName", source),
        el("destName", dest),
        el(
            "destSpec",
            el("diskType", "thin"),
            el("adapterType", "lsiLogic"),
            kind="VirtualDiskSpec",
        ),
        tick=tick,
    )


def move_disk(client: EsxiClient, source: str, dest: str) -> None:
    client.run("MoveVirtualDisk_Task", _DISKS, el("sourceName", source), el("destName", dest))
