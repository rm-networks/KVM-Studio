"""What was done with KVM Studio, by whom and how it ended (F-118).

One JSON line per action in activity.jsonl, readable by the owner's account
only. Bodies of requests are never looked at, so no password can get in: an
action has a kind, a target (the name of a VM, the address of a server) and,
when it failed, the code of the error and the message that came with it.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import threading
import time
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from ..config import state_dir

# Two files of this size at most: several months of ordinary use.
MAX_FILE = 1024 * 1024
MAX_TARGET = 200
MAX_MESSAGE = 500
# No message should hold one; should a server repeat what it was sent, it is not kept.
_SECRET = re.compile(
    r"(?i)\b(passw(?:or)?d|passphrase|secret|token|ticket|cookie|authorization|PVEAPIToken)"
    r"(\"?\s*[=:]\s*)(?:(?:basic|bearer)\s+)?\S+"
)

_VM = r"^/api/vms/(?P<uuid>[^/]+)"
_SERVER = r"^/api/(?:pve|esxi|plugins)/servers/(?P<server>[^/]+)"
_REMOTE = _SERVER + r"/vms/(?P<vmid>[^/]+)"
_CHANGES = "POST PUT PATCH DELETE"

# (methods, path, kind), the first that matches. A route that changes
# something and is not here must be in QUIET: a test checks it.
_KINDS: list[tuple[frozenset[str], re.Pattern[str], str]] = [
    (frozenset(methods.split()), re.compile(f"(?:{path})$"), kind)
    for methods, path, kind in (
        ("POST", r"^/api/auth/login", "login"),
        ("POST", r"^/api/auth/logout", "logout"),
        ("POST", r"^/api/vms", "vm.create"),
        ("DELETE", _VM, "vm.delete"),
        ("PATCH", _VM, "vm.rename"),
        ("POST", _VM + r"/power/(?P<detail>[^/]+)", "vm.power"),
        ("POST", _VM + r"/clone", "vm.clone"),
        ("PUT", _VM + r"/template", "vm.template"),
        ("POST", _VM + r"/(?:move|tidy|import)", "vm.move"),
        ("POST", _VM + r"/export", "vm.export"),
        ("POST", _VM + r"/backups", "backup.make"),
        ("POST", _VM + r"/backups/check", "backup.check"),
        ("PUT", _VM + r"/backups", "backup.settings"),
        ("DELETE", _VM + r"/backups", "backup.delete"),
        ("POST", _VM + r"/snapshots", "snapshot.take"),
        ("POST", _VM + r"/snapshots/(?P<detail>[^/]+)/revert", "snapshot.revert"),
        ("DELETE", _VM + r"/snapshots/(?P<detail>[^/]+)", "snapshot.delete"),
        ("PATCH", _VM + r"/snapshots/(?P<detail>[^/]+)", "snapshot.rename"),
        ("DELETE", _VM + r"/lost-snapshots", "snapshot.delete"),
        ("PUT", _VM + r"/auto-snapshots", "snapshot.schedule"),
        ("POST", _VM + r"/files/send", "files.send"),
        ("POST", _VM + r"/files/fetch", "files.fetch"),
        (_CHANGES, _VM + r"/(?:hardware|nics|cdroms|disks|options|display|usb|passthrough)(?:/.*)?",
         "vm.hardware"),
        ("POST", r"^/api/session/running/(?P<detail>[^/]+)", "vm.stop_all"),
        ("POST", r"^/api/scan/import", "vm.scan"),
        ("POST", r"^/api/import", "vm.import"),
        ("DELETE", r"^/api/library/folders", "folder.delete"),
        ("POST", r"^/api/labs/start", "lab.start"),
        ("POST", r"^/api/labs/stop", "lab.stop"),
        ("POST", r"^/api/labs/import", "lab.import"),
        ("POST", r"^/api/easy-install", "vm.create"),
        ("POST", r"^/api/networks", "network.create"),
        ("DELETE", r"^/api/networks/(?P<target>[^/]+)", "network.delete"),
        ("POST", r"^/api/networks/(?:defaults|import)|^/api/setup/networks", "network.create"),
        ("PUT PATCH POST", r"^/api/networks/(?P<target>[^/]+)"
         r"(?:/(?:bridged|rename|forwards|reservations))?",
         "network.edit"),
        ("PUT", r"^/api/preferences", "preferences"),
        ("POST", r"^/api/preferences/iso-libraries(?:/remove)?", "preferences"),
        (_CHANGES, r"^/api/sharing/accounts/(?P<name>[^/]+)", "sharing.account"),
        ("DELETE", r"^/api/sharing/sessions/[^/]+", "sharing.close"),
        ("POST", r"^/api/isos/access/fix|^/api/setup/libvirt-group", "privileged"),
        ("POST", r"^/api/setup/drivers/(?P<detail>[^/]+)", "driver"),
        ("POST", r"^/api/uninstall(?:/package)?", "uninstall"),
        ("POST", r"^/api/updates/install", "update"),
        ("POST", r"^/api/scripts/[^/]+/run", "script"),
        ("POST", r"^/api/plugins/(?P<name>[^/]+)/(?:server-)?actions/[^/]+", "plugin"),
        ("POST", r"^/api/plugins/(?P<name>[^/]+)/(?:allow|refuse)", "plugin_edit"),
        ("POST", r"^/api/plugins", "plugin_edit"),
        ("DELETE", r"^/api/plugins/(?P<name>[^/]+)", "plugin_edit"),
        ("POST PUT DELETE", r"^/api/scripts(?:/[^/]+)?", "script_edit"),
        ("POST", r"^/api/(?:pve|esxi|plugins)/servers|^/api/pve/managers|^/api/peers",
         "server.connect"),
        ("POST", _SERVER + r"/disconnect", "server.disconnect"),
        ("POST", r"^/api/peers/(?P<peer>[^/]+)/disconnect", "server.disconnect"),
        ("POST", r"^/api/peers/(?P<peer>[^/]+)/(?:download|upload)", "vm.copy"),
        ("POST", r"^/api/handover/out", "vm.given"),
        ("POST", r"^/api/handover/in/[^/]+/finish", "vm.taken"),
        ("DELETE", _SERVER, "server.forget"),
        ("DELETE", r"^/api/peers/(?P<peer>[^/]+)", "server.forget"),
        ("PATCH", _SERVER + r"$", "server.rename"),
        ("PATCH", r"^/api/peers/(?P<peer>[^/]+)", "server.rename"),
        ("POST", _SERVER + r"/vms", "vm.create"),
        ("DELETE", _REMOTE, "vm.delete"),
        ("PUT", _REMOTE, "vm.hardware"),
        ("POST", _REMOTE + r"/power", "vm.power"),
        ("POST", _REMOTE + r"/template", "vm.template"),
        ("POST", _REMOTE + r"/clone", "vm.clone"),
        ("PUT", _REMOTE + r"/lock", "vm.lock"),
        ("POST", _REMOTE + r"/(?:remote-)?migrate", "vm.migrate"),
        ("POST", _REMOTE + r"/(?:download|transfer)", "vm.copy"),
        ("POST", _SERVER + r"/upload", "vm.copy"),
        ("POST", _REMOTE + r"/snapshots", "snapshot.take"),
        ("POST", _REMOTE + r"/snapshots/(?P<detail>[^/]+)/revert", "snapshot.revert"),
        ("DELETE", _REMOTE + r"/snapshots/(?P<detail>[^/]+)", "snapshot.delete"),
        ("POST", _REMOTE + r"/backup", "backup.make"),
        ("POST", _SERVER + r"/backup-jobs/[^/]+/run", "backup.make"),
        (_CHANGES, _SERVER + r"/backup-jobs(?:/[^/]+)?", "backup.settings"),
        ("POST", _SERVER + r"/nodes/[^/]+/restore", "backup.restore"),
        ("DELETE", _SERVER + r"/nodes/[^/]+/backups", "backup.delete"),
        ("POST", _REMOTE + r"/files/send", "files.send"),
        ("POST", _REMOTE + r"/files/fetch", "files.fetch"),
        (_CHANGES, _REMOTE + r"/(?:(?:disks|drives|cdroms|nics)(?:/.*)?|clipboard)", "vm.hardware"),
        ("POST", _SERVER + r"/nodes/[^/]+/power", "server.power"),
        ("POST", _SERVER + r"/nodes/[^/]+/shell|" + _REMOTE.replace("server>", "server2>")
         + r"/terminal", "server.shell"),
        ("POST", _SERVER + r"/nodes/[^/]+/images(?:/url)?", "image.add"),
        ("DELETE", _SERVER + r"/nodes/[^/]+/images", "image.delete"),
        (_CHANGES, _SERVER + r"/(?:nodes/[^/]+/)?(?:networks(?:/.*)?|(?:apply|discard)-networks)",
         "network.edit"),
        (_CHANGES, _SERVER + r"/access/(?:pools|permissions|users(?:/[^/]+)?)", "server.access"),
        ("POST", _SERVER + r"/storages/[^/]+/imports", "server.storage"),
    )
]  # fmt: skip

# Routes that change nothing worth telling: a console, a display order, notes.
QUIET = re.compile(
    r"^/api/(auth/(link|redeem)|restart|copies/unfinished/[^/]+|tasks/[^/]+/cancel"
    r"|library/(order|folders.*)|server-folders(/order|/closed)?|plugins/[^/]+/windows/.+"
    r"|updates/(check|skip)|diagnostics/disks|labs/(places|layout|plan)|tutorials/[^/]+|networks/([^/]+/plan|diagnosis)|(scan|import)/plan|vms/[^/]+/(notes|guest-tools.*)"
    r"|(pve|esxi)/servers/[^/]+/vms/[^/]+/(console|clipboard/(send|fetch)|guest-tools.*)"
    # The pieces of a copy, told once by its beginning or its end.
    r"|handover/(in|[^/]+/[^/]+|(in|out)/[^/]+/(disks/[^/]+|firmware)))$"
)


@dataclass(slots=True)
class Entry:
    """One action, as written."""

    time: float
    kind: str
    # "owner", "auto" for what KVM Studio does by itself, or the address of a guest.
    who: str = "owner"
    target: str = ""
    detail: str = ""
    # The code of the error; None when it went well.
    error: str | None = None
    # What the component that refused said, for the diagnosis.
    message: str = ""


@dataclass(slots=True)
class Pending:
    """The action a request asks for, which its work can complete."""

    entry: Entry
    # Ends with a task, long after the request.
    deferred: bool = False


_current: ContextVar[Pending | None] = ContextVar("activity", default=None)


def kind_of(method: str, path: str) -> tuple[str, dict[str, str]] | None:
    """The kind of action of a request and what its path names."""
    for methods, pattern, kind in _KINDS:
        if method in methods and (match := pattern.match(path)):
            return kind, {k: unquote(v) for k, v in match.groupdict().items() if v}
    return None


def about(target: str) -> None:
    """Says what the current request acts on, when its path does not."""
    pending = _current.get()
    if pending is not None:
        pending.entry.target = target


class Activity:
    def __init__(self, path: Path | None = None) -> None:
        self._path = path
        self._lock = threading.Lock()

    @property
    def path(self) -> Path:
        return self._path or state_dir() / "activity.jsonl"

    def add(self, entry: Entry) -> None:
        """Never fails: a full disk must not stop what is being told."""
        entry.target = _plain(entry.target)
        entry.detail = _plain(entry.detail)
        entry.message = _plain(_SECRET.sub(r"\1\2***", entry.message), MAX_MESSAGE)
        line = json.dumps(asdict(entry), ensure_ascii=False) + "\n"
        with self._lock, contextlib.suppress(OSError):
            path = self.path
            path.parent.mkdir(parents=True, exist_ok=True)
            with contextlib.suppress(FileNotFoundError):
                if path.stat().st_size > MAX_FILE:
                    os.replace(path, self._older())
            flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
            with os.fdopen(os.open(path, flags, 0o600), "a", encoding="utf-8") as out:
                out.write(line)

    def latest(self, count: int) -> list[Entry]:
        """The last actions, most recent first."""
        lines: list[str] = []
        with self._lock:
            for path in (self._older(), self.path):
                with contextlib.suppress(OSError):
                    lines += path.read_text(encoding="utf-8", errors="replace").splitlines()
        found = (_read(line) for line in reversed(lines))
        entries = []
        for entry in found:
            if entry is not None:
                entries.append(entry)
                if len(entries) == count:
                    break
        return entries

    def _older(self) -> Path:
        return self.path.with_suffix(".1.jsonl")


def masked(text: str) -> str:
    """Without the passwords and tokens a message may repeat."""
    return _SECRET.sub(r"\1\2***", text)


def _plain(text: str, most: int = MAX_TARGET) -> str:
    return "".join(c if c.isprintable() else " " for c in text)[:most]


def _read(line: str) -> Entry | None:
    """A line cut by a crash or edited by hand is left out."""
    try:
        data: dict[str, Any] = json.loads(line)
        error = data["error"]
        return Entry(
            time=float(data["time"]),
            kind=str(data["kind"]),
            who=str(data["who"]),
            target=str(data["target"]),
            detail=str(data["detail"]),
            error=None if error is None else str(error),
            message=str(data.get("message", "")),  # absent before 1.2.3
        )
    except (ValueError, KeyError, TypeError):
        return None


def begin(kind: str, target: str, detail: str) -> Pending:
    pending = Pending(Entry(time.time(), kind, target=target, detail=detail))
    _current.set(pending)
    return pending


def drop() -> None:
    """Nothing to tell about the current request, after all."""
    pending = _current.get()
    if pending is not None:
        pending.deferred = True


def defer() -> Entry | None:
    """The action of the current request, now told by the task it started."""
    pending = _current.get()
    if pending is None or pending.deferred:
        return None
    pending.deferred = True
    return pending.entry
