"""Give the calling user access to libvirt.

Its service is started if nothing listens, the account joins the libvirt
group, and the sockets open to it at once: a session already open only gets
the group at the next login.

No parameters: the account is the one the kernel reports for the peer
process, the group, services and sockets are fixed here. Root and system
accounts are refused.
"""

from __future__ import annotations

import grp
import pwd
import re
import stat
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from ..config import HelperConfig
from ..errors import HelperError
from ..polkit import Peer
from . import Runner, Task, expect_keys

ACTION = "org.kvmstudio.helper.join-libvirt"
GROUP = "libvirt"
UID_MIN = 1000
NOBODY = 65534
_NAME = re.compile(r"[a-z_][a-z0-9_.-]*\$?")

# One service for everything, or one for each kind of object.
SINGLE = "libvirtd.socket"
MODULAR = tuple(
    f"{name}.socket"
    for name in ("virtqemud", "virtnetworkd", "virtstoraged", "virtnodedevd", "virtsecretd")
)
UNITS = Path("/usr/lib/systemd/system")
SOCKETS = Path("/run/libvirt")
# What a program that manages VMs opens; the services reach the others themselves.
SOCKET_NAMES = ("libvirt-sock", "virtqemud-sock")

# Replaced in tests.
user_by_uid: Callable[[int], pwd.struct_passwd] = pwd.getpwuid
group_by_name: Callable[[str], grp.struct_group] = grp.getgrnam


def _start_service(runner: Runner) -> None:
    """Starts the service of this system, unless one listens already."""
    choices = [
        units for units in ((SINGLE,), MODULAR) if all((UNITS / unit).is_file() for unit in units)
    ]
    if not choices:
        raise HelperError("failed", "no libvirt service on this system: is libvirt installed?")
    for question in ("is-active", "is-enabled"):
        for units in choices:
            try:
                # The service may run without its socket: either is an answer.
                either = [units[0], units[0].replace(".socket", ".service")]
                runner(["systemctl", question, "--quiet", "--", *either], ())
            except HelperError:
                continue
            if question == "is-enabled":
                runner(["systemctl", "start", "--", *units], ())
            return
    runner(["systemctl", "enable", "--now", "--", *choices[-1]], ())


def _open_sockets(runner: Runner, uid: int) -> None:
    for name in SOCKET_NAMES:
        path = SOCKETS / name
        try:
            found = path.lstat()
        except FileNotFoundError:
            continue
        # Its folder belongs to root: nobody can swap it meanwhile. Open to
        # everyone, polkit decides instead.
        if stat.S_ISSOCK(found.st_mode) and found.st_mode & 0o006 != 0o006:
            runner(["setfacl", "-m", f"u:{uid}:rw", "--", str(path)], ())


def prepare(params: Mapping[str, object], config: HelperConfig, peer: Peer) -> Task:
    expect_keys(params, set())
    if peer.uid < UID_MIN or peer.uid == NOBODY:
        raise HelperError("not_allowed", f"uid {peer.uid} is not a regular user account")
    try:
        user = user_by_uid(peer.uid)
    except KeyError:
        raise HelperError("not_allowed", f"uid {peer.uid} has no account") from None
    if not _NAME.fullmatch(user.pw_name):
        raise HelperError("not_allowed", f"unexpected account name for uid {peer.uid}")
    try:
        group = group_by_name(GROUP)
    except KeyError:
        raise HelperError("failed", f"no {GROUP} group: is libvirt installed?") from None

    def run(runner: Runner) -> dict[str, Any]:
        _start_service(runner)
        already = user.pw_name in group.gr_mem or user.pw_gid == group.gr_gid
        if not already:
            runner(["usermod", "-a", "-G", GROUP, "--", user.pw_name], ())
        _open_sockets(runner, user.pw_uid)
        return {"user": user.pw_name, "already": already}

    return run
