"""Can QEMU read this file? Checked the way the kernel would for QEMU's user.

QEMU (qemu:///system) runs as an unprivileged user, 107:107 on Fedora, read from
libvirt's capabilities. It needs search permission on every parent folder and
read permission on the file, through mode bits or POSIX ACLs. With SELinux,
libvirt relabels images itself, which only works where the filesystem stores
labels (not on FAT, exFAT, NTFS through FUSE...).
"""

from __future__ import annotations

import contextlib
import errno
import grp
import os
import pwd
import re
import shlex
import stat
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path

import libvirt
from lxml import etree

from ..types import IsoAccess as AccessReport
from .connection import LibvirtConnection
from .domain_xml import disks_of
from .sandbox import NO_ID, NOBODY, in_flatpak

ACL_XATTR = "system.posix_acl_access"
ACL_USER_OBJ, ACL_USER, ACL_GROUP_OBJ, ACL_GROUP, ACL_MASK, ACL_OTHER = 1, 2, 4, 8, 16, 32
R, X = 4, 1


@dataclass(frozen=True, slots=True)
class Identity:
    uid: int
    gid: int
    groups: frozenset[int]
    name: str | None


def qemu_identity(capabilities_xml: str) -> Identity | None:
    """uid/gid from the DAC base label in libvirt's capabilities ("+107:+107")."""
    root = etree.fromstring(
        capabilities_xml.encode(), parser=etree.XMLParser(resolve_entities=False)
    )
    for model in root.iterfind("host/secmodel"):
        if model.findtext("model") != "dac":
            continue
        label = model.findtext("baselabel[@type='kvm']") or model.findtext("baselabel") or ""
        match = re.fullmatch(r"\+?(\d+):\+?(\d+)", label.strip())
        if match:
            uid, gid = int(match.group(1)), int(match.group(2))
            return identity_for(uid, gid)
    return None


def identity_for(uid: int, gid: int) -> Identity:
    try:
        name = pwd.getpwuid(uid).pw_name
    except KeyError:
        name = None
    groups = {gid}
    if name:
        groups.update(g.gr_gid for g in grp.getgrall() if name in g.gr_mem)
    return Identity(uid, gid, frozenset(groups), name)


def _acl_entries(path: Path) -> list[tuple[int, int, int]] | None:
    try:
        raw = os.getxattr(path, ACL_XATTR)
    except OSError:
        return None
    if len(raw) < 4 or struct.unpack("<I", raw[:4])[0] != 2:
        return None
    return [struct.unpack("<HHI", raw[i : i + 8]) for i in range(4, len(raw) - 7, 8)]


def allowed(path: Path, who: Identity, want: int) -> bool:
    """POSIX permission check (with ACLs) for an arbitrary identity."""
    st = path.stat()
    if who.uid == 0:
        return True
    acl = _acl_entries(path)
    if in_flatpak():
        # Another account is not told from QEMU there: it is given the benefit of the doubt.
        if st.st_uid == NOBODY:
            return True
        if any(t == ACL_USER and i == NO_ID and p & want == want for t, p, i in acl or ()):
            return True
    if acl is None:
        if st.st_uid == who.uid:
            bits = (st.st_mode >> 6) & 7
        elif st.st_gid in who.groups:
            bits = (st.st_mode >> 3) & 7
        else:
            bits = st.st_mode & 7
        return bits & want == want
    mask = next((perm for tag, perm, _id in acl if tag == ACL_MASK), 7)
    if st.st_uid == who.uid:
        return next(p for t, p, _ in acl if t == ACL_USER_OBJ) & want == want
    for tag, perm, ident in acl:
        if tag == ACL_USER and ident == who.uid:
            return perm & mask & want == want
    group_perms = [
        perm
        for tag, perm, ident in acl
        if (tag == ACL_GROUP_OBJ and st.st_gid in who.groups)
        or (tag == ACL_GROUP and ident in who.groups)
    ]
    if group_perms:
        return any(perm & mask & want == want for perm in group_perms)
    return next(p for t, p, _ in acl if t == ACL_OTHER) & want == want


def selinux_enforcing() -> bool:
    try:
        return Path("/sys/fs/selinux/enforce").read_text().strip() == "1"
    except OSError:
        return False


def has_labels(path: Path) -> bool:
    try:
        os.getxattr(path, "security.selinux")
    except OSError as exc:
        return exc.errno not in (errno.ENOTSUP, errno.EOPNOTSUPP)
    return True


def check(path: str, who: Identity | None, *, selinux: bool | None = None) -> AccessReport:
    target = Path(path)
    label = None if who is None else (who.name or f"{who.uid}:{who.gid}")
    report = AccessReport(path=path, identity=label, readable=True)
    if not target.exists():
        report.readable = False
        report.problems.append(("missing", path))
        return report
    user = (who.name or str(who.uid)) if who else None
    if who is not None and who.uid != os.getuid():
        for parent in reversed(target.resolve().parents):
            if not allowed(parent, who, X):
                report.readable = False
                report.problems.append(("no_search", str(parent)))
                report.commands.append(f"setfacl -m u:{user}:x {shlex.quote(str(parent))}")
        if stat.S_ISREG(target.stat().st_mode) and not allowed(target, who, R):
            report.readable = False
            report.problems.append(("no_read", path))
            report.commands.append(f"setfacl -m u:{user}:r {shlex.quote(path)}")
    if (selinux if selinux is not None else selinux_enforcing()) and not has_labels(target):
        report.readable = False
        report.problems.append(("no_labels", path))
    return report


def grant_search_on_own_folders(report: AccessReport, who: Identity) -> list[str]:
    """Let QEMU traverse the folders of the report that belong to this user.

    Folders above an ISO library (the home folder, say) are the user's own:
    the user may change their ACL without the helper. Returns the folders done.
    """
    done = []
    for kind, path in report.problems:
        folder = Path(path)
        if kind != "no_search" or not folder.is_dir() or folder.stat().st_uid != os.getuid():
            continue
        try:
            result = subprocess.run(  # noqa: S603
                ["setfacl", "-m", f"u:{who.uid}:x", "--", str(folder)],  # noqa: S607
                capture_output=True,
                check=False,
            )
        except OSError:
            break  # no setfacl: the dialog still shows the command
        if result.returncode == 0:
            done.append(path)
    return done


def open_the_way(conn: LibvirtConnection, uuid: str) -> None:
    """Let QEMU reach the files of a VM that starts.

    A home folder is closed to other accounts on most distributions: a library
    inside it would only hold VMs that cannot start. As above, only folders of
    this user change, and only by the right to go through them.
    """
    if conn.uri.rstrip("/").endswith("/session"):
        return

    def op(c: libvirt.virConnect) -> tuple[str, str]:
        return c.getCapabilities(), c.lookupByUUIDString(uuid).XMLDesc(0)

    capabilities, xml = conn.run(op)
    who = qemu_identity(capabilities)
    if who is None:
        return
    root = etree.fromstring(xml.encode(), parser=etree.XMLParser(resolve_entities=False))
    for path in {d.path for d in disks_of(root) if d.path and d.path.startswith("/")}:
        with contextlib.suppress(OSError):
            grant_search_on_own_folders(check(path, who, selinux=False), who)
