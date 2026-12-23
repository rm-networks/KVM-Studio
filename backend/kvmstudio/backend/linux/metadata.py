"""KVM Studio's own fields, kept in the <metadata> element of each domain."""

from __future__ import annotations

import libvirt
from lxml import etree

from ...config import Config
from ...paths import LIBRARY_KEY, noted_root

NAMESPACE = "https://github.com/rm-networks/kvm-studio/ns/1.0"
PREFIX = "kvmstudio"

_PARSER = etree.XMLParser(resolve_entities=False)


def metadata_folder(xml: str) -> str | None:
    root = etree.fromstring(xml.encode(), parser=_PARSER)
    node = root.find(f"metadata/{{{NAMESPACE}}}vm/{{{NAMESPACE}}}folder")
    if node is None:
        return None
    return (node.text or "").strip()


def metadata_values(xml: str) -> dict[str, str]:
    """Every field KVM Studio keeps in <metadata> (folder, profile, keyboard...)."""
    return metadata_of(etree.fromstring(xml.encode(), parser=_PARSER))


def metadata_of(root: etree._Element) -> dict[str, str]:
    """The same, from a definition already parsed."""
    vm = root.find(f"metadata/{{{NAMESPACE}}}vm")
    if vm is None:
        return {}
    return {
        etree.QName(child).localname: (child.text or "").strip()
        for child in vm
        if isinstance(child.tag, str)
    }


def put_metadata(root: etree._Element, **values: str) -> None:
    """The same in a definition already parsed; an empty value removes the field."""
    kept = {k: v for k, v in {**metadata_of(root), **values}.items() if v or k not in values}
    metadata = root.find("metadata")
    if metadata is None:
        metadata = etree.SubElement(root, "metadata")
    for old in metadata.findall(f"{{{NAMESPACE}}}vm"):
        metadata.remove(old)
    vm = etree.SubElement(metadata, f"{{{NAMESPACE}}}vm", nsmap={PREFIX: NAMESPACE})
    for key, value in kept.items():
        etree.SubElement(vm, f"{{{NAMESPACE}}}{key}").text = value


def set_metadata(dom: libvirt.virDomain, **values: str) -> None:
    """Update some fields of our <metadata> element, keeping the others."""
    current = metadata_values(dom.XMLDesc(0))
    current.update(values)
    vm = etree.Element("vm")
    for key, value in current.items():
        etree.SubElement(vm, key).text = value
    # Transient domains have no persistent config, only the live one.
    flags = libvirt.VIR_DOMAIN_AFFECT_CONFIG if dom.isPersistent() else 0
    if dom.isActive():
        flags |= libvirt.VIR_DOMAIN_AFFECT_LIVE
    dom.setMetadata(
        libvirt.VIR_DOMAIN_METADATA_ELEMENT,
        etree.tostring(vm).decode(),
        PREFIX,
        NAMESPACE,
        flags,
    )


def set_metadata_folder(dom: libvirt.virDomain, folder: str, config: Config) -> None:
    set_metadata(dom, folder=folder, **{LIBRARY_KEY: noted_root(config)})


def notes(xml: str) -> str:
    return notes_of(etree.fromstring(xml.encode(), parser=_PARSER))


def notes_of(root: etree._Element) -> str:
    # The description element, shown by virt-manager as well.
    return root.findtext("description", "") or ""
