"""Folders of the host shared with a VM (virtiofs).

libvirt starts virtiofsd as root. The program of the package stands in between
(packaging/bin/kvm-studio-virtiofsd): it gives up root for the owner of the
folder before anything is read, so a guest, even its root, does what that person
could do in that folder and nothing more. For that, a folder must belong to the
person who shares it.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import libvirt
from lxml import etree

from ...config import Config
from ..common.folder_rules import check_folder, check_name
from ..errors import Conflict, NotFound, Unsupported
from ..types import SharedFolder
from .connection import LibvirtConnection
from .hardware import domain_xml

PROGRAM = Path("/usr/bin/kvm-studio-virtiofsd")
# The first one that translates the accounts of the guest.
OLDEST = (1, 13)


def check_program(program: Path = PROGRAM) -> None:
    if not program.is_file():
        raise Unsupported("folder.no_program", f"{program} is missing")
    try:
        said = subprocess.run(  # noqa: S603
            [str(program), "--version"], capture_output=True, text=True, timeout=10, check=True
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise Unsupported("folder.no_virtiofsd", str(exc)) from exc
    found = re.search(r"(\d+)\.(\d+)", said)
    if found is None or (int(found[1]), int(found[2])) < OLDEST:
        raise Unsupported("folder.old_virtiofsd", said.strip())


def _shared(root: etree._Element) -> list[etree._Element]:
    return [
        f
        for f in root.iterfind("devices/filesystem")
        if (driver := f.find("driver")) is not None and driver.get("type") == "virtiofs"
    ]


def _name(folder: etree._Element) -> str:
    target = folder.find("target")
    return target.get("dir", "") if target is not None else ""


def _read(folder: etree._Element) -> SharedFolder:
    source, binary = folder.find("source"), folder.find("binary")
    return SharedFolder(
        name=_name(folder),
        path=(source.get("dir") or "") if source is not None else "",
        read_only=folder.find("readonly") is not None,
        # Made by another program: virtiofsd keeps the rights of root.
        as_root=binary is None or binary.get("path") != str(PROGRAM),
    )


def all_folders(conn: LibvirtConnection, uuid: str) -> list[SharedFolder]:
    return conn.run(lambda c: [_read(f) for f in _shared(domain_xml(c, uuid)[1])])


def _share_memory(root: etree._Element) -> None:
    """virtiofsd reads and writes straight in the memory of the VM."""
    backing = root.find("memoryBacking")
    if backing is None:
        backing = etree.Element("memoryBacking")
        after = root.find("currentMemory")
        (after if after is not None else root.find("memory")).addnext(backing)  # type: ignore[union-attr]
    if backing.find("source") is None and backing.find("hugepages") is None:
        etree.SubElement(backing, "source", type="memfd")
    access = backing.find("access")
    if access is None:
        access = etree.SubElement(backing, "access")
    access.set("mode", "shared")


def add(
    conn: LibvirtConnection, config: Config, uuid: str, name: str, path: str, *, read_only: bool
) -> SharedFolder:
    check_name(name)
    folder, only_read = check_folder(config, path)
    check_program()

    def op(c: libvirt.virConnect) -> SharedFolder:
        dom, root = domain_xml(c, uuid)
        if dom.isActive():
            raise Conflict("vm.not_shut_off", "Power the virtual machine off first")
        if name in {_name(f) for f in root.iterfind("devices/filesystem")}:
            raise Conflict("folder.exists", f"{name} is already shared")
        _share_memory(root)
        new = etree.Element("filesystem", type="mount", accessmode="passthrough")
        root.find("devices").append(new)  # type: ignore[union-attr]
        etree.SubElement(new, "driver", type="virtiofs")
        etree.SubElement(new, "binary", path=str(PROGRAM))
        etree.SubElement(new, "source", dir=str(folder))
        etree.SubElement(new, "target", dir=name)
        if read_only or only_read:
            etree.SubElement(new, "readonly")
        c.defineXML(etree.tostring(root).decode())
        return _read(new)

    return conn.run(op)


def remove(conn: LibvirtConnection, uuid: str, name: str) -> None:
    def op(c: libvirt.virConnect) -> None:
        dom, root = domain_xml(c, uuid)
        if dom.isActive():
            raise Conflict("vm.not_shut_off", "Power the virtual machine off first")
        found = next((f for f in _shared(root) if _name(f) == name), None)
        if found is None:
            raise NotFound("folder.not_shared", f"{name} is not shared")
        found.getparent().remove(found)  # type: ignore[union-attr]
        backing = root.find("memoryBacking")
        if backing is not None and not _shared(root):
            # Only what sharing needed.
            for tag, value in (("source", {"type": "memfd"}), ("access", {"mode": "shared"})):
                child = backing.find(tag)
                if child is not None and dict(child.items()) == value:
                    backing.remove(child)
            if len(backing) == 0:
                root.remove(backing)
        c.defineXML(etree.tostring(root).decode())

    conn.run(op)
