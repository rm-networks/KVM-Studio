"""Files and disks in the datastores of an ESXi server, named "[datastore] folder/name"."""

from __future__ import annotations

from collections.abc import Callable

from ..services.patience import RESTART_S
from .client import DATACENTER, EsxiClient, el, ref

_FILES = ("FileManager", "ha-nfc-file-manager")
# Not a task: the server answers once it is done, and its disk may be busy.
_FOLDER_S = 300.0
_DISKS = ("VirtualDiskManager", "ha-vdiskmanager")
# A vCenter server has several; the call that reads "[datastore]" wants to know which.
_WHERE, _FROM, _TO = (
    ref(name, ("Datacenter", DATACENTER))
    for name in ("datacenter", "sourceDatacenter", "destDatacenter")
)


def make_folder(client: EsxiClient, path: str) -> None:
    client.call("MakeDirectory", _FILES, el("name", path), _WHERE, timeout=_FOLDER_S)


def delete(client: EsxiClient, path: str) -> None:
    """A file, or a folder with what is in it."""
    client.run("DeleteDatastoreFile_Task", _FILES, el("name", path), _WHERE)


def copy_disk(
    client: EsxiClient, source: str, dest: str, on_progress: Callable[[float], None]
) -> None:
    """A thin disk made of another one, whatever its form; on_progress may raise to give up."""
    client.run(
        "CopyVirtualDisk_Task",
        _DISKS,
        el("sourceName", source),
        _FROM,
        el("destName", dest),
        _TO,
        el(
            "destSpec",
            el("diskType", "thin"),
            el("adapterType", "lsiLogic"),
            kind="VirtualDiskSpec",
        ),
        on_progress=lambda _task, part: on_progress(part),
        silence=RESTART_S,
    )


def move_disk(client: EsxiClient, source: str, dest: str) -> None:
    client.run(
        "MoveVirtualDisk_Task",
        _DISKS,
        *(el("sourceName", source), _FROM),
        *(el("destName", dest), _TO),
    )
