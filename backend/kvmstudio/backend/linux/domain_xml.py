"""Read the parts of a libvirt domain XML that KVM Studio reasons about."""

from __future__ import annotations

from lxml import etree

from ..types import DiskRef


def parse(xml: str) -> etree._Element:
    return _parse(xml)


def _parse(xml: str) -> etree._Element:
    return etree.fromstring(xml.encode(), parser=etree.XMLParser(resolve_entities=False))


def disks(xml: str) -> list[DiskRef]:
    return disks_of(_parse(xml))


def disks_of(root: etree._Element) -> list[DiskRef]:
    """The disks of a definition already parsed."""
    result = []
    for disk in root.iterfind("devices/disk"):
        source = disk.find("source")
        path = None
        if source is not None:
            path = source.get("file") or source.get("dev")
        backing = []
        store = disk.find("backingStore")
        while store is not None:
            src = store.find("source")
            if src is not None and (p := src.get("file") or src.get("dev")):
                backing.append(p)
            store = store.find("backingStore")
        target = disk.find("target")
        driver = disk.find("driver")
        result.append(
            DiskRef(
                device=disk.get("device", "disk"),
                source_type=disk.get("type", "file"),
                path=path,
                target=target.get("dev", "") if target is not None else "",
                readonly=disk.find("readonly") is not None,
                backing_paths=tuple(backing),
                format=(driver.get("type") if driver is not None else None) or "raw",
            )
        )
    return result


def nvram_path(xml: str) -> str | None:
    return nvram_of(_parse(xml))


def nvram_of(root: etree._Element) -> str | None:
    """The UEFI variables file of a definition already parsed."""
    node = root.find("os/nvram")
    if node is None:
        return None
    # Recent libvirt may describe the file with a <source file=.../> child.
    source = node.find("source")
    if source is not None and source.get("file"):
        return source.get("file")
    return node.text.strip() if node.text and node.text.strip() else None
