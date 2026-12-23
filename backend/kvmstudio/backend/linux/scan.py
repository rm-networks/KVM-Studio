"""Scanning a folder for virtual machines: disks grouped by folder, libvirt definitions.

What was found is listed first, with the VMs libvirt already knows marked.
The ones picked are then defined in libvirt, their files left where they are
or copied or moved into the KVM-Studio tree (never anywhere else). Their
library folders are rebuilt from the tree they were found in.
"""

from __future__ import annotations

from pathlib import Path

import libvirt
from lxml import etree

from ...config import Config
from ...errors import ApiException
from ...names import is_file_name
from ...paths import library_root, resolve
from ...services.library import create_folder
from .. import BackendError
from ..common import found_files, qemu_img
from ..profiles import PROFILES
from ..types import FoundVm as Found
from ..types import NewVm
from ..types import ScanChoice as Choice
from ..types import ScanMode as Mode
from ..types import ScanOutcome as Outcome
from . import create, disk_format, domain_xml, networks
from .connection import LibvirtConnection
from .metadata import set_metadata_folder

_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, remove_blank_text=True)


def _known(conn: LibvirtConnection) -> tuple[dict[Path, str], dict[str, str], set[str]]:
    """Disk files in use, UUIDs and names of the domains libvirt has."""

    def op(c: libvirt.virConnect) -> list[tuple[str, str, str]]:
        return [
            (d.name(), d.UUIDString(), d.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE))
            for d in c.listAllDomains()
        ]

    files: dict[Path, str] = {}
    uuids: dict[str, str] = {}
    names: set[str] = set()
    for name, uuid, xml in conn.run(op):
        names.add(name)
        uuids[uuid] = name
        for disk in domain_xml.disks(xml):
            if disk.path:
                files[resolve(disk.path)] = name
    return files, uuids, names


def _definition(path: Path) -> tuple[str, str, etree._Element] | None:
    try:
        root = etree.parse(str(path), _PARSER).getroot()
    except (etree.XMLSyntaxError, OSError):
        return None
    if root.tag != "domain" or not root.findtext("name"):
        return None
    return root.findtext("name", ""), root.findtext("uuid", ""), root


def _disk_paths(root: etree._Element, directory: Path) -> list[str]:
    """Disk files of a definition; one gone from its old place is looked for next to it."""
    paths = []
    for source in root.iterfind("devices/disk[@device='disk']/source"):
        path = source.get("file")
        if not path:
            continue
        if not Path(path).exists() and (directory / Path(path).name).is_file():
            path = str(directory / Path(path).name)
        paths.append(path)
    return paths


def scan(conn: LibvirtConnection, top_path: str) -> list[Found]:
    top = found_files.checked_top(top_path)
    files, uuids, _names = _known(conn)
    found: list[Found] = []
    for here, names in found_files.walk(top):
        folder, vm_name = found_files.place(top, here)
        taken: set[str] = set()
        for name in (n for n in names if n.lower().endswith(".xml")):
            parsed = _definition(here / name)
            if parsed is None:
                continue
            dom_name, uuid, root = parsed
            disks = _disk_paths(root, here)
            taken.update(Path(d).name for d in disks)
            in_use = next((files[resolve(d)] for d in disks if resolve(d) in files), None)
            found.append(
                Found(
                    id=str(here / name),
                    name=dom_name,
                    folder=folder,
                    disks=disks,
                    definition=str(here / name),
                    known=uuids.get(uuid) or in_use,
                )
            )
        disks = [
            str(here / n)
            for n in names
            if n.lower().endswith(".qcow2") and n not in taken and not n.startswith(".")
        ]
        if disks:
            in_use = next((files[resolve(d)] for d in disks if resolve(d) in files), None)
            found.append(
                Found(
                    id=str(here),
                    name=vm_name or Path(disks[0]).stem,
                    folder=folder,
                    disks=disks,
                    known=in_use,
                    uefi=qemu_img.has_gpt(Path(disks[0]), "qcow2"),
                )
            )
    return found


def _picked(conn: LibvirtConnection, top: str, choices: list[Choice]) -> list[tuple[Found, Mode]]:
    by_id = {f.id: f for f in scan(conn, top)}
    picked = []
    for choice in choices:
        item = by_id.get(choice.id)
        if item is None:
            raise ApiException(404, "scan.gone", f"{choice.id} is no longer there")
        if item.known is not None:
            raise ApiException(409, "scan.known", f"{item.name} is already in libvirt")
        picked.append((item, choice.mode))
    return picked


def plan(
    conn: LibvirtConnection, config: Config, top: str, choices: list[Choice]
) -> list[tuple[str, str]]:
    """Exact copies and moves an import would make: (from, to)."""
    moves = []
    for item, mode in _picked(conn, top, choices):
        if mode == "keep":
            continue
        target = found_files.target_dir(config, item)
        moves += [(d, str(target / Path(d).name)) for d in item.disks]
    return moves


def _file_disks(root: etree._Element) -> list[tuple[etree._Element, etree._Element, str]]:
    """(disk, source, declared format) of each hard disk backed by a file."""
    found = []
    for disk in root.iterfind("devices/disk[@device='disk']"):
        source = disk.find("source")
        if source is None or not source.get("file"):
            continue
        driver = disk.find("driver")
        found.append((disk, source, (driver.get("type") if driver is not None else None) or "raw"))
    return found


def _formats(item: Found) -> list[str]:
    """Format of each disk: from the definition found with it, else from its name."""
    if item.definition is not None:
        declared = [f for _d, _s, f in _file_disks(etree.parse(item.definition, _PARSER).getroot())]
        if len(declared) == len(item.disks):
            return declared
    return [qemu_img.format_from_name(d) for d in item.disks]


def _define(conn: LibvirtConnection, config: Config, item: Found, disks: list[str]) -> None:
    if item.definition is not None:
        root = etree.parse(item.definition, _PARSER).getroot()
        for (disk, source, fmt), path in zip(_file_disks(root), disks, strict=False):
            source.set("file", path)
            chain = disk_format.checked_chain(Path(path), fmt, config, confined=False)
            disk_format.set_backing_store(disk, fmt, chain)
        xml = etree.tostring(root).decode()
        dom = conn.run(lambda c: c.defineXML(xml))
        set_metadata_folder(dom, item.folder, config)
        return
    profile = PROFILES["other"]
    create.create_vm(
        conn,
        config,
        NewVm(
            name=item.name,
            folder=item.folder,
            profile="other",
            iso=None,
            existing_disk=disks[0],
            extra_disks=disks[1:],
            disk_gib=0,
            nics=found_files.first_nic(networks.list_networks(conn), profile.nic_model),
            disk_bus=profile.disk_bus,
            disk_format="qcow2",
            preallocate=False,
            memory_mib=profile.memory_mib,
            vcpus=profile.vcpus,
            # Firmware from the disk: a GPT disk was installed for UEFI.
            uefi=item.uefi,
        ),
    )


def import_found(
    conn: LibvirtConnection, config: Config, top: str, choices: list[Choice]
) -> Outcome:
    outcome = Outcome()
    _files, _uuids, names = _known(conn)
    for item, mode in _picked(conn, top, choices):
        try:
            if not is_file_name(item.name) or item.name in names:
                raise ApiException(409, "vm.exists", f"{item.name} already exists")
            if item.folder:
                root = library_root(config)
                if root is not None and not (root / item.folder).is_dir():
                    create_folder(config, item.folder)
            disks = found_files.bring_in(item, _formats(item), mode, config)
            _define(conn, config, item, disks)
        except (BackendError, libvirt.libvirtError) as exc:
            detail = exc.detail if isinstance(exc, ApiException) else str(exc)
            outcome.failed.append((item.name, detail))
            continue
        names.add(item.name)
        outcome.imported.append(item.name)
    return outcome
