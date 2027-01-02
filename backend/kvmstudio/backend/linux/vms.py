"""VMs as the core sees them: summaries and records, read from libvirt, and the
changes the library makes to their definitions."""

from __future__ import annotations

import contextlib
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING

import libvirt
from lxml import etree

from ...config import Config
from ...paths import rebased, resolve
from .. import errors as e
from ..common import qemu_img
from ..types import CloseAction, DirectBoot, DomainSummary, PowerAction, VmFiles, VmRecord
from . import domain_xml, firmware, iso_access, live_copy, tpm
from .connection import LibvirtConnection, summarize
from .disk_format import set_backing_store
from .errors import facet, kind_of
from .metadata import metadata_of, notes_of, set_metadata

if TYPE_CHECKING:
    from ...services.library import Placement

_PARSER = etree.XMLParser(resolve_entities=False)
# KEY_ENTER of Linux.
_ENTER = 28


def record_of(summary: DomainSummary, active: bool, xml: str) -> VmRecord:
    """The record of a domain from one of its definitions (parsed once)."""
    root = domain_xml.parse(xml)
    return VmRecord(
        uuid=summary.uuid,
        name=summary.name,
        active=active,
        disks=tuple(domain_xml.disks_of(root)),
        nvram=domain_xml.nvram_of(root),
        metadata=metadata_of(root),
        summary=summary,
        notes=notes_of(root),
    )


def _files(c: libvirt.virConnect, live: bool) -> list[VmFiles]:
    rows = []
    for dom in c.listAllDomains():
        try:
            root = domain_xml.parse(dom.XMLDesc(_flags(live)))
        except libvirt.libvirtError as exc:
            # Undefined between the listing and the lookup.
            if exc.get_error_code() != libvirt.VIR_ERR_NO_DOMAIN:
                raise
            continue
        rows.append(
            VmFiles(
                uuid=dom.UUIDString(),
                name=dom.name(),
                # The id the listing gave: -1 for a domain that is not running.
                active=dom.ID() != -1,
                disks=tuple(domain_xml.disks_of(root)),
                nvram=domain_xml.nvram_of(root),
                metadata=metadata_of(root),
            )
        )
    return rows


def definition(xml: str) -> VmRecord:
    """The record of a definition alone, not defined in libvirt (found in a folder)."""
    root = etree.fromstring(xml.encode(), parser=_PARSER)
    summary = DomainSummary(
        uuid=root.findtext("uuid", ""),
        name=root.findtext("name", ""),
        state="shutoff",
        vcpus=0,
        memory_mib=0,
        persistent=True,
    )
    return record_of(summary, False, xml)


def placement(xml: str, config: Config, others: Iterable[str] = ()) -> Placement:
    """Where a definition puts its VM in the library, among other definitions."""
    from ...services.library import placement as of_records

    return of_records(definition(xml), config, [definition(x) for x in others])


def _flags(live: bool) -> int:
    # The live definition holds what runs now (hot-plugged devices, the chain
    # libvirt opened); the inactive one, what the next start will use.
    return 0 if live else libvirt.VIR_DOMAIN_XML_INACTIVE


def _record(dom: libvirt.virDomain, live: bool) -> VmRecord:
    return record_of(summarize(dom), bool(dom.isActive()), dom.XMLDesc(_flags(live)))


def _records(c: libvirt.virConnect, live: bool) -> list[VmRecord]:
    # Which domains are persistent, in one call rather than one per domain.
    persistent = {
        d.UUIDString() for d in c.listAllDomains(libvirt.VIR_CONNECT_LIST_DOMAINS_PERSISTENT)
    }
    rows = []
    for dom in c.listAllDomains():
        try:
            summary = summarize(dom, dom.UUIDString() in persistent)
            # The id the listing gave: -1 for a domain that is not running.
            active = dom.ID() != -1
            rows.append(record_of(summary, active, dom.XMLDesc(_flags(live))))
        except libvirt.libvirtError as exc:
            # Undefined between the listing and the lookup.
            if exc.get_error_code() != libvirt.VIR_ERR_NO_DOMAIN:
                raise
    return rows


def _running(c: libvirt.virConnect) -> list[libvirt.virDomain]:
    return sorted(
        c.listAllDomains(libvirt.VIR_CONNECT_LIST_DOMAINS_ACTIVE), key=lambda d: d.name().casefold()
    )


def rewrite_paths(xml: str, old: Path, new: Path) -> str:
    """Point disk sources and the NVRAM file under old/ to the same place under new/."""
    root = etree.fromstring(xml.encode(), parser=_PARSER)
    for source in root.iterfind("devices/disk/source"):
        for attr in ("file", "dev"):
            if value := source.get(attr):
                source.set(attr, rebased(value, old, new))
    nvram = root.find("os/nvram")
    if nvram is not None:
        src = nvram.find("source")
        if src is not None and src.get("file"):
            src.set("file", rebased(src.get("file") or "", old, new))
        elif nvram.text and nvram.text.strip():
            nvram.text = rebased(nvram.text.strip(), old, new)
    return etree.tostring(root).decode()


@facet
class Vms:
    def __init__(self, conn: LibvirtConnection) -> None:
        self._conn = conn

    def summaries(self) -> list[DomainSummary]:
        return self._conn.list_domains()

    def files(self, *, live: bool = False) -> list[VmFiles]:
        """Every VM with its files: what the library needs, without reading states."""
        return self._conn.run(lambda c: _files(c, live))

    def records(self, *, live: bool = False) -> list[VmRecord]:
        """Every VM with its files and notes, in the order libvirt lists them."""
        return self._conn.run(lambda c: _records(c, live))

    def record(self, uuid: str, *, live: bool = False) -> VmRecord:
        return self._conn.run(lambda c: _record(c.lookupByUUIDString(uuid), live))

    def set_metadata(self, uuid: str, **values: str) -> None:
        """Change some of KVM Studio's fields kept with the VM, keeping the others."""
        self._conn.run(lambda c: set_metadata(c.lookupByUUIDString(uuid), **values))

    def rebase_files(self, uuid: str, old_dir: Path, new_dir: Path) -> None:
        """The VM's files under old_dir now live under new_dir (its folder moved)."""

        def op(c: libvirt.virConnect) -> None:
            xml = c.lookupByUUIDString(uuid).XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE)
            c.defineXML(rewrite_paths(xml, old_dir, new_dir))

        self._conn.run(op)

    def repoint_disks(self, uuid: str, moves: Mapping[str, str]) -> None:
        """Disks moved one by one: each old path now lives at its new path."""

        def op(c: libvirt.virConnect) -> None:
            xml = c.lookupByUUIDString(uuid).XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE)
            tree = etree.fromstring(xml.encode(), parser=_PARSER)
            for source in tree.iterfind("devices/disk/source"):
                path = source.get("file")
                if path is not None and path in moves:
                    source.set("file", moves[path])
            c.defineXML(etree.tostring(tree).decode())

        self._conn.run(op)

    def adopt_copies(self, uuid: str, copies: Mapping[str, str]) -> None:
        """Disks replaced by full copies: each copy holds every block, it has no base."""

        def op(c: libvirt.virConnect) -> None:
            xml = c.lookupByUUIDString(uuid).XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE)
            tree = etree.fromstring(xml.encode(), parser=_PARSER)
            for disk in tree.iterfind("devices/disk"):
                source = disk.find("source")
                path = source.get("file") if source is not None else None
                if source is None or path is None or path not in copies:
                    continue
                source.set("file", copies[path])
                fmt = qemu_img.format_from_name(copies[path])
                driver = disk.find("driver")
                if driver is None:
                    driver = etree.Element("driver", name="qemu")
                    disk.insert(0, driver)
                driver.set("type", fmt)
                set_backing_store(disk, fmt, [])
            c.defineXML(etree.tostring(tree).decode())

        self._conn.run(op)

    def undefine(self, uuid: str, *, delete_nvram: bool) -> None:
        """Forget the VM, with its saved state and its snapshots; its disks stay."""

        def op(c: libvirt.virConnect) -> None:
            flags = (
                libvirt.VIR_DOMAIN_UNDEFINE_MANAGED_SAVE
                | libvirt.VIR_DOMAIN_UNDEFINE_SNAPSHOTS_METADATA
            )
            dom = c.lookupByUUIDString(uuid)
            if domain_xml.nvram_path(dom.XMLDesc(0)):
                flags |= (
                    libvirt.VIR_DOMAIN_UNDEFINE_NVRAM
                    if delete_nvram
                    else libvirt.VIR_DOMAIN_UNDEFINE_KEEP_NVRAM
                )
            dom.undefineFlags(flags)

        self._conn.run(op)

    def stop_copies(self, folder: Path) -> None:
        """Ends the copies of disks a KVM Studio that is gone was making in this folder."""
        self._conn.run(lambda c: live_copy.stop_into(c, folder))

    def snapshot_count(self, uuid: str) -> int:
        return self._conn.run(lambda c: int(c.lookupByUUIDString(uuid).snapshotNum(0)))

    def power(self, uuid: str, action: PowerAction) -> None:
        def op(c: libvirt.virConnect) -> None:
            from .options import start_flags, started

            dom = c.lookupByUUIDString(uuid)
            if bool(dom.isActive()) == (action == "start"):
                state = "running" if action == "start" else "not running"
                raise e.Conflict("libvirt.invalid_state", f"The virtual machine is {state}")
            if action == "start":
                # UEFI variables rebuilt once after Secure Boot was turned on or off.
                flags = start_flags(dom.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE))
                dom.createWithFlags(flags)
                if flags:
                    started(dom)
            elif action == "shutdown":
                dom.shutdownFlags(0)
            elif action == "reboot":
                dom.reboot(0)
            elif action == "reset":
                dom.reset(0)
            elif action == "pause":
                dom.suspend()
            elif action == "resume":
                dom.resume()
            else:
                dom.destroy()

        if action == "start":
            iso_access.open_the_way(self._conn, uuid)
        self._conn.run(op)

    def first_start(self, uuid: str, boot: DirectBoot) -> None:
        """Start with this kernel, this time only: the definition kept does not change."""

        def op(c: libvirt.virConnect) -> None:
            dom = c.lookupByUUIDString(uuid)
            if dom.isActive():
                raise e.Conflict("libvirt.invalid_state", "The virtual machine is running")
            flags = libvirt.VIR_DOMAIN_XML_INACTIVE | libvirt.VIR_DOMAIN_XML_SECURE
            root = etree.fromstring(dom.XMLDesc(flags).encode(), parser=_PARSER)
            system = root.find("os")
            if system is None:
                raise e.Failed("libvirt.error", "This virtual machine has no <os>")
            for tag, value in (
                ("kernel", str(boot.kernel)),
                ("initrd", str(boot.initrd)),
                ("cmdline", boot.command_line),
            ):
                etree.SubElement(system, tag).text = value
            for end in root.iterfind("on_reboot"):
                end.text = "destroy"
            c.createXML(etree.tostring(root).decode(), 0)

        iso_access.open_the_way(self._conn, uuid)
        self._conn.run(op)

    def press_enter(self, uuid: str) -> None:
        def op(c: libvirt.virConnect) -> None:
            c.lookupByUUIDString(uuid).sendKey(libvirt.VIR_KEYCODE_SET_LINUX, 50, [_ENTER], 1, 0)

        self._conn.run(op)

    def ended_by_itself(self, uuid: str) -> bool:
        state, reason = self._conn.run(lambda c: c.lookupByUUIDString(uuid).state())
        # Unknown once libvirt was restarted since.
        by_itself = (libvirt.VIR_DOMAIN_SHUTOFF_SHUTDOWN, libvirt.VIR_DOMAIN_SHUTOFF_UNKNOWN)
        return state == libvirt.VIR_DOMAIN_SHUTOFF and reason in by_itself

    def rename(self, uuid: str, name: str) -> None:
        # libvirt only renames shut-off domains and reports a clear error otherwise.
        self._conn.run(lambda c: c.lookupByUUIDString(uuid).rename(name, 0))

    def running(self) -> list[tuple[str, str]]:
        """(uuid, name) of the running VMs, by name."""
        return self._conn.run(lambda c: [(d.UUIDString(), d.name()) for d in _running(c)])

    def stop_running(self, action: CloseAction) -> list[tuple[str, e.BackendError | None]]:
        """Suspend, shut down or power off every running VM; each name with its failure."""

        def op(c: libvirt.virConnect) -> list[tuple[str, e.BackendError | None]]:
            result: list[tuple[str, e.BackendError | None]] = []
            for dom in _running(c):
                try:
                    if action == "suspend":
                        # Saved to disk; libvirt restores it at the next start.
                        dom.managedSave(0)
                    elif action == "shutdown":
                        dom.shutdownFlags(0)
                    else:
                        dom.destroy()
                    result.append((dom.name(), None))
                except libvirt.libvirtError as exc:
                    kind, code = kind_of(exc)
                    result.append((dom.name(), kind(code, str(exc))))
            return result

        return self._conn.run(op)

    def firmware_variables(self, uuid: str, dest: Path) -> bool | None:
        return firmware.export_variables(self._conn, uuid, dest)

    def set_firmware_variables(self, uuid: str, source: Path) -> bool:
        return firmware.import_variables(self._conn, uuid, source)

    def tpm_state(self, uuid: str, dest: Path) -> bool | None:
        return tpm.export_state(self._conn, uuid, dest)

    def set_tpm_state(self, uuid: str, source: Path) -> bool:
        return tpm.import_state(self._conn, uuid, source)

    def tpm_too_new(self, source: Path) -> bool:
        return tpm.too_new(source)

    def set_template(self, uuid: str, template: bool) -> None:
        def op(c: libvirt.virConnect) -> list[Path]:
            dom = c.lookupByUUIDString(uuid)
            if dom.isActive() or not dom.isPersistent():
                raise e.Conflict("vm.not_shut_off", "Power the virtual machine off first")
            if template and dom.hasManagedSaveImage(0):
                raise e.Conflict("template.suspended", "The virtual machine has a saved state")
            if template and dom.snapshotNum(0):
                raise e.Conflict("template.has_snapshots", "The virtual machine has snapshots")
            if template and dom.autostart():
                dom.setAutostart(0)
            set_metadata(dom, template="yes" if template else "no")
            return [
                resolve(d.path)
                for d in domain_xml.disks(dom.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE))
                if d.device == "disk" and d.source_type == "file" and d.path
            ]

        for path in self._conn.run(op):
            # A file of another account keeps its mode: KVM Studio still refuses to
            # start the template, only other programs could.
            with contextlib.suppress(OSError):
                mode = path.stat().st_mode
                path.chmod(mode & ~0o222 if template else mode | 0o200)

    def linked_clones(self, uuid: str) -> list[str]:
        from .clone import linked_clones

        return linked_clones(self._conn, uuid)
