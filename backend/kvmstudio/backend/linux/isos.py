"""ISO images as the hypervisor sees them: whether QEMU may read them, the
rights the helper grants on ISO libraries, and the CD drives of a VM."""

from __future__ import annotations

from pathlib import Path

import libvirt
from lxml import etree

from ..errors import BackendError
from ..types import Drive, IsoAccess
from . import helper_client, iso_access
from .connection import LibvirtConnection
from .errors import facet

# The helper did not take part (not running, or an older one): the library
# still works for browsing.
WITHOUT_HELPER = {"helper.unavailable", "helper.unknown_operation"}
# Removing: nothing the helper knows of.
NOT_THE_HELPERS = WITHOUT_HELPER | {"helper.not_declared", "helper.admin_library"}

_PARSER = etree.XMLParser(resolve_entities=False)


@facet
class Isos:
    def __init__(self, conn: LibvirtConnection) -> None:
        self._conn = conn

    def _identity(self) -> iso_access.Identity | None:
        # A session connection runs QEMU as the user: no other identity to test.
        if self._conn.uri.rstrip("/").endswith("/session"):
            return None
        return iso_access.qemu_identity(self._conn.run(lambda c: c.getCapabilities()))

    def access(self, path: str) -> IsoAccess:
        """Whether QEMU can read the image at path, and what keeps it from it."""
        return iso_access.check(path, self._identity())

    def fix_access(self, path: str) -> None:
        """Grant QEMU the rights it needs inside an ISO library (asks for the password)."""
        helper_client.call("iso_acl", {"path": path})
        # The folders above the library that the user owns: no root needed.
        who = self._identity()
        if who is not None:
            iso_access.grant_search_on_own_folders(iso_access.check(path, who), who)

    def cdroms(self, uuid: str) -> list[Drive]:
        """The CD drives of a VM, as it runs now."""

        def op(c: libvirt.virConnect) -> str:
            return str(c.lookupByUUIDString(uuid).XMLDesc(0))

        root = etree.fromstring(self._conn.run(op).encode(), parser=_PARSER)
        found = []
        for disk in root.iterfind("devices/disk[@device='cdrom']"):
            target = disk.find("target")
            source = disk.find("source")
            found.append(
                Drive(
                    target=target.get("dev", "") if target is not None else "",
                    bus=target.get("bus", "") if target is not None else "",
                    path=source.get("file") if source is not None else None,
                    device="cdrom",
                    format=None,
                )
            )
        return found

    def declared_libraries(self) -> list[str] | None:
        """Folders whose rights may be fixed; None when nothing keeps such a list."""
        try:
            result = helper_client.call("list_iso_libraries", {})
        except BackendError as exc:
            if exc.code in WITHOUT_HELPER:
                return None
            raise
        return [str(lib["path"]) for lib in result.get("libraries", [])]

    def declare_library(self, path: Path) -> Path | None:
        """Declare a new ISO library; the folder as checked, None when not declared."""
        try:
            return Path(helper_client.call("add_iso_library", {"path": str(path)})["path"])
        except BackendError as exc:
            if exc.code not in WITHOUT_HELPER:
                raise
            return None

    def withdraw_library(self, path: Path) -> list[str]:
        """Forget an ISO library; the rights taken back."""
        try:
            return list(helper_client.call("remove_iso_library", {"path": str(path)})["removed"])
        except BackendError as exc:
            if exc.code not in NOT_THE_HELPERS:
                raise
            return []
