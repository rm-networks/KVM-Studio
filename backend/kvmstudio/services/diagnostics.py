"""Help > Diagnostics: what is wrong on this computer, with its VMs, and what to do (F-131).

Looks and asks, changes nothing. Each part runs on its own: one that fails or
hangs is told as such, and the others still answer. The interface has a text
for each code; the report has the codes, and no name nor address.
"""

from __future__ import annotations

import getpass
import ipaddress
import os
import platform
import re
import shutil
import socket
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as TooLong
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .. import __version__
from ..backend import Backend, BackendError
from ..backend.common import qemu_img
from ..backend.errors import from_native
from ..backend.types import VmRecord
from ..config import Config
from ..paths import library_root
from ..plugin_api import Problem
from . import journal, net_check
from .bluescreen import blue_screens
from .guest_files import GuestFiles

Status = Literal["ok", "info", "warn", "fail"]
Part = Literal["host", "storage", "networks", "vms", "plugins", "app"]
PARTS: tuple[Part, ...] = ("host", "storage", "networks", "vms", "plugins", "app")
_ORDER = {"fail": 0, "warn": 1, "info": 2, "ok": 3}

GIB = 1024**3
LOW_SPACE = 10 * GIB
NO_SPACE = 2 * GIB
PART_TIMEOUT_S = 45
RECENT_DAYS = 14


@dataclass(frozen=True, slots=True)
class Finding:
    part: Part
    status: Status
    code: str
    # What it is about: a VM, a disk, a network.
    about: str = ""
    detail: str = ""


# How the agent of a VM is reached: given by the API, which knows it.
Agent = Callable[[str], GuestFiles]
# What the plugins have to say, with the name of each.
Extra = Callable[[], list[tuple[str, Problem]]]


def diagnose(
    backend: Backend, config: Config, agent: Agent, extra: Extra = list, *, deep: bool
) -> list[Finding]:
    """deep: also read every disk of the VMs that are off, which takes a while."""
    work: dict[Part, Callable[[], list[Finding]]] = {
        "host": lambda: _host(backend),
        "storage": lambda: _storage(backend, config),
        "networks": lambda: _networks(backend),
        "vms": lambda: _vms(backend, agent, deep=deep),
        "plugins": lambda: [
            Finding("plugins", p.status, "plugin.said", name, "|".join((p.text, p.hint)))
            for name, p in extra()
        ],
        "app": lambda: _app(),
    }
    pool = ThreadPoolExecutor(max_workers=len(work), thread_name_prefix="diagnostics")
    try:
        started = {part: pool.submit(run) for part, run in work.items()}
        end = time.monotonic() + (3600 if deep else PART_TIMEOUT_S)
        found: list[Finding] = []
        for part in PARTS:
            try:
                found += started[part].result(max(0.0, end - time.monotonic()))
            except TooLong:
                found.append(Finding(part, "warn", "part.too_long"))
            except Exception as exc:
                known = from_native(exc)
                about = known.code if known else type(exc).__name__
                found.append(Finding(part, "warn", "part.failed", about, str(exc)))
        return sorted(found, key=lambda f: (PARTS.index(f.part), _ORDER[f.status]))
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def _host(backend: Backend) -> list[Finding]:
    levels: dict[str, Status] = {"ok": "ok", "warn": "warn", "fail": "fail"}
    found = [
        Finding("host", levels[c.level], f"check.{c.id}", detail=c.detail)
        for c in backend.setup.host_checks()
    ]
    usage = backend.platform.usage(Path(Path(sys.prefix).anchor))
    free = usage.memory_total - usage.memory_used
    status: Status = "ok" if free > usage.memory_total * 0.1 else "warn"
    code = "memory.ok" if status == "ok" else "memory.low"
    found.append(Finding("host", status, code, detail=_size(free)))
    return found


def _size(value: int) -> str:
    return f"{value / GIB:.1f} GB"


def _storage(backend: Backend, config: Config) -> list[Finding]:
    root = library_root(config)
    if root is None:
        return [Finding("storage", "warn", "library.unset")]
    if not root.is_dir():
        return [Finding("storage", "fail", "library.missing", str(root))]
    found = [_room(root)]
    # The qcow2 disks that would no longer fit if the guests filled them.
    growing = 0
    for record in backend.vms.records():
        for disk in record.disks:
            path = Path(disk.path or "")
            if disk.format != "qcow2" or not path.is_file() or path.is_relative_to(root) is False:
                continue
            info = qemu_img.image_info(path, "qcow2")
            if info is not None:
                room = int(info.get("virtual-size", 0)) - int(info.get("actual-size", 0))
                growing += max(0, room)
    free = shutil.disk_usage(root).free
    if growing > free:
        found.append(
            Finding("storage", "info", "library.overcommitted", _size(growing), _size(free))
        )
    for library in config.iso_libraries:
        there = os.access(library.path, os.R_OK | os.X_OK) and library.path.is_dir()
        code = "iso.ok" if there else "iso.missing"
        found.append(
            Finding("storage", "ok" if there else "warn", code, library.name, str(library.path))
        )
    return found


def _room(folder: Path) -> Finding:
    disk = shutil.disk_usage(folder)
    about, detail = str(folder), _size(disk.free)
    if disk.free < NO_SPACE:
        return Finding("storage", "fail", "room.none", about, detail)
    if disk.free < LOW_SPACE and disk.free < disk.total * 0.1:
        return Finding("storage", "warn", "room.low", about, detail)
    return Finding("storage", "ok", "room.ok", about, detail)


def _networks(backend: Backend) -> list[Finding]:
    return [
        Finding("networks", f.status, f"net.{f.code}", f.about, f.detail)
        for f in net_check.diagnose(backend)
    ]


def _vms(backend: Backend, agent: Agent, *, deep: bool) -> list[Finding]:
    records = backend.vms.records()
    if not records:
        return [Finding("vms", "info", "vm.none")]
    with ThreadPoolExecutor(max_workers=4) as pool:
        parts = list(pool.map(lambda r: _vm(backend, r, agent, deep=deep), records))
    found = [f for part in parts for f in part]
    fine = len(records) - len({f.about for f in found if f.status in ("warn", "fail")})
    return [*found, Finding("vms", "ok", "vm.fine", str(fine), str(len(records)))]


def _vm(backend: Backend, record: VmRecord, agent: Agent, *, deep: bool) -> list[Finding]:
    name, found = record.summary.name, []
    if record.summary.state == "crashed":
        found.append(Finding("vms", "fail", "vm.crashed", name))
    for disk in record.disks:
        if disk.path is None or disk.source_type != "file":
            continue
        for path in (disk.path, *disk.backing_paths):
            if not Path(path).exists() and _readable_folder(Path(path)):
                code = "vm.no_media" if disk.device == "cdrom" else "vm.no_disk"
                status: Status = "warn" if disk.device == "cdrom" else "fail"
                found.append(Finding("vms", status, code, name, path))
                break
        else:
            if deep and disk.device == "disk" and not record.active:
                found += _checked(name, Path(disk.path), disk.format)
    if record.summary.state == "running":
        found += _windows(backend, record, agent)
    return found


def _readable_folder(path: Path) -> bool:
    """A folder one may not read tells nothing of what is in it."""
    return os.access(path.parent, os.X_OK) if path.parent.exists() else True


def _checked(name: str, path: Path, fmt: str) -> list[Finding]:
    if fmt != "qcow2" or not os.access(path, os.R_OK):
        return []
    sound = qemu_img.is_sound(path, fmt)
    code = "vm.disk_sound" if sound else "vm.disk_damaged"
    return [Finding("vms", "ok" if sound else "fail", code, name, str(path))]


def _windows(backend: Backend, record: VmRecord, agent: Agent) -> list[Finding]:
    """Its last blue screens, when it is a Windows whose agent answers."""
    if not record.metadata.get("profile", "").startswith("windows"):
        return []
    name = record.summary.name
    if not backend.guest_tools.agent_responds(record.uuid):
        return [Finding("vms", "info", "vm.no_agent", name)]
    try:
        screens = blue_screens(agent(record.uuid))
    except BackendError:
        return []
    since = time.strftime("%Y-%m-%d", time.gmtime(time.time() - RECENT_DAYS * 86400))
    return [
        Finding("vms", "warn", "vm.blue_screen", name, f"{s.code}|{s.time}")
        for s in screens
        if s.time[:10] >= since
    ][:3]


def _app() -> list[Finding]:
    today = time.strftime("%Y-%m-%d")
    errors = journal.errors_since(today)
    if errors:
        return [Finding("app", "warn", "app.errors", str(errors))]
    return [Finding("app", "ok", "app.fine")]


def facts(backend: Backend, config: Config, mode: str) -> dict[str, str]:
    """What anyone who helps asks first."""
    known = {
        "KVM Studio": __version__,
        "System": _system(),
        "Kernel": platform.release(),
        "Python": platform.python_version(),
        "Interface": f"{mode}, {config.ui.language}",
    }
    try:
        info = backend.host.info()
        known["Hypervisor"] = f"{info.driver} {info.hypervisor_version}"
        known["libvirt"] = info.libvirt_version
    except BackendError as exc:
        known["Hypervisor"] = exc.code
    usage = backend.platform.usage(Path(Path(sys.prefix).anchor))
    cpu = usage.processor
    known["Processor"] = f"{cpu.model} ({cpu.cores} cores, {cpu.threads} threads)"
    known["Memory"] = f"{_size(usage.memory_used)} used of {_size(usage.memory_total)}"
    return {name: value for name, value in known.items() if value}


def _system() -> str:
    if sys.platform == "win32":
        return f"Windows {platform.version()}"
    try:
        return platform.freedesktop_os_release().get("PRETTY_NAME", "Linux")
    except OSError:
        return "Linux"


_ADDRESS = re.compile(r"(?<![\w.:])[0-9a-fA-F:.]{3,45}(?![\w:])")
_MAC = re.compile(r"\b(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}\b")


def anonymous(text: str, names: list[str]) -> str:
    """Without the names of the person, of this computer and of the VMs, nor addresses."""
    home = str(Path.home())
    text = text.replace(home, "~")
    # The longest first: "web" would cut "web-2" in two.
    for number, name in enumerate(sorted({n for n in names if n}, key=len, reverse=True), 1):
        text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", f"vm-{number}", text)
    for word, mask in ((socket.gethostname(), "<host>"), (_account(), "<user>")):
        if len(word) > 1:
            text = re.sub(rf"(?<![\w-]){re.escape(word)}(?![\w-])", mask, text)
    return _ADDRESS.sub(_hidden, _MAC.sub("<mac>", text))


def _hidden(found: re.Match[str]) -> str:
    """An address, but neither an hour nor a version."""
    text = found[0].rstrip(".:")
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return found[0]
    return found[0] if address.is_loopback else "<address>" + found[0][len(text) :]


def _account() -> str:
    try:
        return getpass.getuser()
    except (OSError, KeyError):
        return ""


def report(backend: Backend, found: list[Finding], known: dict[str, str]) -> str:
    """A text to join to a bug report."""
    try:
        names = [s.name for s in backend.vms.summaries()]
    except BackendError:
        names = []
    # Apart: a VM may be named after a system, or a processor.
    head = ["KVM Studio diagnostics", "", *(f"{name}: {value}" for name, value in known.items())]
    lines = []
    for part in PARTS:
        rows = [f for f in found if f.part == part]
        lines += ["", f"[{part}]"]
        lines += [
            " ".join(s for s in (f"{f.status:<4}", f.code, f.about, f.detail) if s) for f in rows
        ]
    lines += ["", "[log]", *(journal.last_lines() or ["(empty)"])]
    return anonymous("\n".join(head), []) + "\n" + anonymous("\n".join(lines) + "\n", names)
