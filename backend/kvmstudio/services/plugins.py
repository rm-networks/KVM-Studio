"""The plugins of the person (F-134): found, allowed one by one, then loaded.

A plugin is Python code with every right of the account: none runs before the
owner allowed it, and one whose files changed since is asked for again.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import logging
import re
import secrets
import shutil
import sys
import tempfile
import threading
import tomllib
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, Field, ValidationError, field_validator

from ..config import config_dir
from ..errors import ApiException
from ..plugin_api import (
    SUPPORTED,
    LocalVm,
    Login,
    Place,
    PluginApi,
    PluginError,
    Problem,
    Server,
    ServerType,
    Session,
    Vm,
    Window,
)
from ..private_files import write_private
from ..pve import client as tls
from ..pve.servers import Connections

log = logging.getLogger(__name__)

MANIFEST = "plugin.toml"
CODE = "plugin.py"
MAX_FILES = 500
MAX_SIZE = 20 * 1024 * 1024
MAX_PAGES = 50
_ID = re.compile(r"^[a-z][a-z0-9_]{1,30}$")
PREFIX = "plug-"
T = TypeVar("T")
Status = Literal["off", "on", "changed", "failed", "unusable"]


class Manifest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    version: str = Field(default="", max_length=30)
    description: str = Field(default="", max_length=500)
    author: str = Field(default="", max_length=100)
    # The version of plugin_api it was written for.
    api: int

    @field_validator("name", "version", "description", "author")
    @classmethod
    def _printable(cls, value: str) -> str:
        if not value.isprintable():
            raise ValueError("control character")
        return value


@dataclass(slots=True)
class Plugin:
    id: str
    status: Status
    manifest: Manifest | None = None
    digest: str = ""
    # Why it is unusable, or failed.
    error: str = ""
    api: PluginApi = field(default_factory=PluginApi)


def _digest(folder: Path) -> str:
    """Of the names and contents of its files; links and outsized plugins are refused."""
    total, count = 0, 0
    digest = hashlib.sha256()
    for path in sorted(folder.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"{path.name} is a link")
        if path.is_dir() or "__pycache__" in path.parts:
            continue
        count, total = count + 1, total + path.stat().st_size
        if count > MAX_FILES or total > MAX_SIZE:
            raise ValueError("too large")
        name = path.relative_to(folder).as_posix().encode()
        content = hashlib.sha256(path.read_bytes()).digest()
        digest.update(len(name).to_bytes(4, "big") + name + content)
    return digest.hexdigest()


class Plugins:
    def __init__(self, folder: Path | None = None, allowed: Path | None = None) -> None:
        self._folder, self._allowed = folder, allowed
        self._lock = threading.RLock()
        self._loaded: dict[str, Plugin] = {}
        self._servers: dict[str, PluginServers] = {}
        # The windows opened: the plugin and the folder of the page, under a key only
        # the interface was told.
        self._pages: dict[str, tuple[str, Path]] = {}

    @property
    def folder(self) -> Path:
        return self._folder or config_dir() / "plugins"

    @property
    def _list(self) -> Path:
        return self._allowed or config_dir() / "plugins.json"

    def _read_allowed(self) -> dict[str, str]:
        try:
            found = json.loads(self._list.read_bytes())
        except (OSError, ValueError):
            return {}
        return {str(k): str(v) for k, v in found.items()} if isinstance(found, dict) else {}

    def _write_allowed(self, allowed: dict[str, str]) -> None:
        write_private(self._list, json.dumps(allowed, indent=2).encode() + b"\n")

    # Finding them

    def _look(self, folder: Path) -> Plugin:
        try:
            manifest = Manifest.model_validate(
                tomllib.loads((folder / MANIFEST).read_text(encoding="utf-8"))
            )
            digest = _digest(folder)
        except (OSError, ValueError, ValidationError) as exc:
            return Plugin(folder.name, "unusable", error=str(exc)[:300])
        found = Plugin(folder.name, "off", manifest, digest)
        if manifest.api not in SUPPORTED:
            known = " or ".join(map(str, SUPPORTED))
            found.status, found.error = "unusable", f"API {manifest.api}, not {known}"
        elif not (folder / CODE).is_file():
            found.status, found.error = "unusable", f"no {CODE}"
        return found

    def all(self) -> list[Plugin]:
        allowed = self._read_allowed()
        found = []
        folders = self.folder.iterdir() if self.folder.is_dir() else ()
        with self._lock:
            for folder in sorted(folders):
                if not folder.is_dir() or folder.is_symlink() or not _ID.match(folder.name):
                    continue
                plugin = self._look(folder)
                loaded = self._loaded.get(plugin.id)
                if loaded is not None and loaded.digest == plugin.digest:
                    plugin = loaded
                elif plugin.status == "off" and plugin.id in allowed:
                    # Allowed, but not in this state: or it would be loaded.
                    plugin.status = "changed"
                found.append(plugin)
        return found

    def get(self, plugin_id: str) -> Plugin:
        for plugin in self.all():
            if plugin.id == plugin_id:
                return plugin
        raise ApiException(404, "plugin.not_found", f"no plugin {plugin_id[:40]}")

    # Running them

    def load_allowed(self) -> None:
        """At the start: the ones allowed, in the very state they were allowed in."""
        allowed = self._read_allowed()
        for plugin in self.all():
            if plugin.manifest and allowed.get(plugin.id) == plugin.digest:
                self._load(plugin)

    def allow(self, plugin_id: str, digest: str) -> Plugin:
        """digest: of what the person was shown."""
        plugin = self.get(plugin_id)
        if plugin.status == "unusable":
            raise ApiException(409, "plugin.unusable", plugin.error)
        if plugin.digest != digest:
            raise ApiException(409, "plugin.changed", plugin_id)
        with self._lock:
            self._write_allowed({**self._read_allowed(), plugin_id: digest})
            self._load(plugin)
        return plugin

    def refuse(self, plugin_id: str) -> None:
        """Its servers are left at once; its code leaves the memory at the next start."""
        with self._lock:
            allowed = self._read_allowed()
            allowed.pop(plugin_id, None)
            self._write_allowed(allowed)
            self._loaded.pop(plugin_id, None)
            self._servers.pop(plugin_id, None)

    def _load(self, plugin: Plugin) -> None:
        folder = self.folder / plugin.id
        name = f"kvmstudio_plugin_{plugin.id}"
        data = self.folder.with_name("plugin-data") / plugin.id
        plugin.api, plugin.error = PluginApi(data), ""
        try:
            for known in [m for m in sys.modules if m == name or m.startswith(f"{name}.")]:
                del sys.modules[known]
            # A package, so that "from .other import x" finds its other files.
            spec = importlib.util.spec_from_file_location(
                name, folder / CODE, submodule_search_locations=[str(folder)]
            )
            if spec is None or spec.loader is None:
                raise PluginError(f"no {CODE}")
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
            module.register(plugin.api)
            for window in plugin.api.windows:
                if not (folder / window.page).is_file():
                    raise PluginError(f"no {window.page}")
            plugin.status = "on"
        except Exception as exc:
            log.warning("plugin %s", plugin.id, exc_info=exc)
            plugin.status, plugin.error = "failed", f"{type(exc).__name__}: {exc}"[:300]
            plugin.api = PluginApi()
        with self._lock:
            self._loaded[plugin.id] = plugin
            self._servers.pop(plugin.id, None)
            if plugin.api.server_type is not None:
                self._servers[plugin.id] = PluginServers(plugin.id, plugin.api.server_type)

    # Adding and removing them

    def add(self, archive: bytes) -> Plugin:
        """From a ZIP file: the folder of the plugin, or its files. It stays off."""
        with tempfile.TemporaryDirectory() as made:
            place = Path(made) / "plugin"
            place.mkdir()
            _unpack(archive, place)
            inside = [p for p in place.iterdir() if p.name != "__MACOSX"]
            if not (place / MANIFEST).is_file() and len(inside) == 1 and inside[0].is_dir():
                place = inside[0]
            plugin = self._look(place)
            if plugin.manifest is None:
                raise ApiException(422, "plugin.unusable", plugin.error)
            plugin_id = re.sub(r"[^a-z0-9]+", "_", plugin.manifest.name.lower()).strip("_")[:31]
            if place.name != "plugin" and _ID.match(place.name):
                plugin_id = place.name
            if not _ID.match(plugin_id):
                raise ApiException(422, "plugin.unusable", plugin.manifest.name)
            target = self.folder / plugin_id
            with self._lock:
                self.folder.mkdir(parents=True, exist_ok=True)
                if target.is_symlink():
                    raise ApiException(409, "plugin.unusable", f"{plugin_id} is a link")
                if target.exists():  # a new version: allowed again by the person
                    self._loaded.pop(plugin_id, None)
                    self._servers.pop(plugin_id, None)
                    shutil.rmtree(target)
                shutil.copytree(place, target, ignore=shutil.ignore_patterns("__pycache__"))
        return self.get(plugin_id)

    def remove(self, plugin_id: str) -> None:
        self.get(plugin_id)
        self.refuse(plugin_id)
        shutil.rmtree(self.folder / plugin_id)

    # What they bring

    def active(self) -> list[Plugin]:
        with self._lock:
            return [p for p in self._loaded.values() if p.status == "on"]

    def servers(self, plugin_id: str) -> PluginServers:
        with self._lock:
            found = self._servers.get(plugin_id)
        if found is None:
            raise ApiException(404, "plugin.not_found", f"no server type {plugin_id[:40]}")
        return found

    def server_types(self) -> dict[str, PluginServers]:
        with self._lock:
            return dict(self._servers)

    def servers_of(self, server_id: str) -> PluginServers:
        plugin_id = server_id.removeprefix(PREFIX).rpartition("-")[0]
        return self.servers(plugin_id)

    def problems(self) -> list[tuple[str, Problem]]:
        """What the checks of the plugins say, with the name of each plugin."""
        found: list[tuple[str, Problem]] = []
        for plugin in self.active():
            name = plugin.manifest.name if plugin.manifest else plugin.id
            for check in plugin.api.checks:
                try:
                    found += [(name, problem) for problem in check()]
                except Exception as exc:
                    log.warning("plugin %s: check", plugin.id, exc_info=exc)
                    found.append((name, Problem("warn", _told(exc))))
        return found

    def act(self, plugin_id: str, number: int, vm: LocalVm) -> str:
        actions = next((p.api.actions for p in self.active() if p.id == plugin_id), [])
        if not 0 <= number < len(actions):
            raise ApiException(404, "plugin.not_found", f"no action {number}")
        return str(guarded(lambda: actions[number][1](vm)) or "")[:5000]

    def act_on_server(self, plugin_id: str, number: int, server: Server, vm: Vm | None) -> str:
        """Where the plugin offers it, and nowhere else."""
        plugin = next((p for p in self.active() if p.id == plugin_id), None)
        actions = plugin.api.server_actions if plugin else []
        if not 0 <= number < len(actions):
            raise ApiException(404, "plugin.not_found", f"no action {number}")
        action = actions[number]
        if not action.offered(server, vm):
            raise ApiException(409, "plugin.no_action", action.name)
        given = (server,) if vm is None else (server, vm)
        return str(guarded(lambda: action.run(*given)) or "")[:5000]

    def _window(self, plugin_id: str, number: int, place: Place) -> Window:
        """Where the plugin offers it, and nowhere else."""
        plugin = next((p for p in self.active() if p.id == plugin_id), None)
        windows = plugin.api.windows if plugin else []
        if not 0 <= number < len(windows):
            raise ApiException(404, "plugin.not_found", f"no window {number}")
        if not windows[number].offered(place):
            raise ApiException(409, "plugin.no_action", windows[number].name)
        return windows[number]

    def open_window(self, plugin_id: str, number: int, place: Place) -> tuple[str, str]:
        """The key its page is served under, and the name of the page."""
        window = self._window(plugin_id, number, place)
        if self.get(plugin_id).status != "on":
            raise ApiException(409, "plugin.changed", plugin_id)
        key = secrets.token_urlsafe(32)
        with self._lock:
            while len(self._pages) >= MAX_PAGES:
                del self._pages[next(iter(self._pages))]
            self._pages[key] = (plugin_id, self.folder / plugin_id / window.page.parent)
        return key, window.page.name

    def page_file(self, key: str, name: str) -> Path | None:
        """A file beside the page of an open window."""
        with self._lock:
            plugin_id, folder = self._pages.get(key, ("", Path()))
            if plugin_id not in self._loaded:
                return None
        file = (folder / name).resolve()
        inside = file.is_relative_to(folder.resolve()) and file.is_file()
        return file if inside and "__pycache__" not in file.parts else None

    def ask(self, plugin_id: str, number: int, place: Place, data: Any) -> Any:
        """What the page of a window asks the code of its plugin."""
        window = self._window(plugin_id, number, place)
        answer = window.answer
        if answer is None:
            raise ApiException(409, "plugin.failed", f"{window.name} answers nothing")
        return guarded(lambda: json.loads(json.dumps(answer(data, place))))


def _told(exc: Exception) -> str:
    return str(exc) if isinstance(exc, PluginError) else f"{type(exc).__name__}: {exc}"


def guarded(call: Callable[[], T]) -> T:
    """The code of a plugin: whatever it raises is its own failure."""
    try:
        return call()
    except ApiException:
        raise
    except Exception as exc:
        if not isinstance(exc, PluginError):
            log.warning("plugin", exc_info=exc)
        raise ApiException(502, "plugin.failed", _told(exc)[:1000]) from exc


def _unpack(archive: bytes, place: Path) -> None:
    """Plain files only, inside the folder, and no more than a plugin may hold."""
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as source:
            entries = [e for e in source.infolist() if not e.is_dir()]
            if len(entries) > MAX_FILES or sum(e.file_size for e in entries) > MAX_SIZE:
                raise ApiException(422, "plugin.unusable", "too large")
            for entry in entries:
                path = PurePosixPath(entry.filename)
                kind = entry.external_attr >> 28
                if (
                    path.is_absolute()
                    or ".." in path.parts
                    or "\\" in entry.filename
                    or ":" in entry.filename
                    or kind not in (0, 8)
                ):
                    raise ApiException(422, "plugin.unusable", entry.filename[:200])
                target = place / path
                target.parent.mkdir(parents=True, exist_ok=True)
                with source.open(entry) as packed:
                    data = packed.read(entry.file_size + 1)
                if len(data) != entry.file_size:
                    raise ApiException(422, "plugin.unusable", entry.filename[:200])
                target.write_bytes(data)
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, OSError) as exc:
        raise ApiException(422, "plugin.unusable", str(exc) or "not a ZIP file") from exc


class PluginSession:
    """What a plugin returned, behind the shapes the interface knows."""

    def __init__(self, kind: ServerType, login: Login) -> None:
        self._kind, self._login = kind, login
        self._session: Session | None = None
        self._ids: dict[int, str] = {}

    def login(self, otp: str | None = None) -> None:
        del otp
        self._session = guarded(lambda: self._kind.connect(self._login))

    @property
    def session(self) -> Session:
        return self._there()

    def vm(self, number: int) -> Vm:
        for known, vm in self.vms():
            if known == number:
                return vm
        raise ApiException(404, "pve.no_vm", str(number))

    def _there(self) -> Session:
        if self._session is None:
            raise ApiException(409, "pve.signed_out", self._login.host)
        return self._session

    def vms(self) -> list[tuple[int, Vm]]:
        found = guarded(lambda: list(self._there().vms()))
        numbered = [(number_of(vm.id), vm) for vm in found]
        self._ids = {number: vm.id for number, vm in numbered}
        return numbered

    def power(self, number: int, action: Any) -> None:
        if action not in self._kind.actions:
            raise ApiException(409, "plugin.no_action", str(action))
        if number not in self._ids:
            self.vms()
        if number not in self._ids:
            raise ApiException(404, "pve.no_vm", str(number))
        guarded(lambda: self._there().power(self._ids[number], action))


def number_of(vm_id: str) -> int:
    """The interface numbers the VMs of a server: a name gets one that does not change."""
    if vm_id.isascii() and vm_id.isdigit() and 0 < int(vm_id) < 2**31:
        return int(vm_id)
    return int.from_bytes(hashlib.sha256(vm_id.encode()).digest()[:6], "big") + 2**31


class PluginServers(Connections[PluginSession]):
    """The servers of the type a plugin brings."""

    def __init__(self, plugin_id: str, kind: ServerType) -> None:
        super().__init__()
        self.kind = kind
        self.FILE = f"plugin-{plugin_id}.json"
        self.ID_PREFIX = f"{PREFIX}{plugin_id}-"

    def _certificate(self, host: str, port: int, certificate: str | None) -> str | None:
        return super()._certificate(host, port, certificate) if self.kind.tls else None

    def _open(
        self, host: str, port: int, username: str, secret: str, certificate: str | None
    ) -> PluginSession:
        context = tls.tls_context(certificate) if self.kind.tls else None
        return PluginSession(self.kind, Login(host, port, username, secret, context))

    def _username(self, name: str) -> str:
        name = name.strip()
        if not name or len(name) > 128 or not name.isprintable():
            raise ApiException(422, "pve.bad_username", f"invalid user name: {name}")
        return name
