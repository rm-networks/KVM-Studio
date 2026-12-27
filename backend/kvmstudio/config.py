"""User configuration, read from config.toml in config_dir()."""

from __future__ import annotations

import os
import sys
import tomllib
from pathlib import Path
from typing import Annotated, Literal

import tomli_w
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, field_validator

from .private_files import write_private

ExpandedPath = Annotated[Path, AfterValidator(lambda p: p.expanduser())]


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_default=True)


class InterfaceSettings(_Section):
    mode: Literal["desktop", "web"] = "desktop"


class WebSettings(_Section):
    # HTTP on 127.0.0.1; HTTPS is for LAN sharing (V1).
    port: int = Field(default=60080, ge=1024, le=65535)
    https_port: int = Field(default=60443, ge=1024, le=65535)
    share_on_lan: bool = False
    tls: Literal["auto"] = "auto"
    guest_enabled: bool = True
    login_max_attempts: int = Field(default=5, ge=1, le=100)


class LibvirtSettings(_Section):
    uri: str = Field(default="qemu:///system", min_length=1)


class StorageSettings(_Section):
    # No generic default: the first-run assistant asks for it.
    vm_default_location: ExpandedPath | None = None


class IsoLibrary(_Section):
    name: str = Field(min_length=1)
    path: ExpandedPath
    recursive: bool = True
    extensions: list[str] = Field(default_factory=lambda: [".iso", ".img"])


class DefaultsSettings(_Section):
    firmware: Literal["uefi", "bios"] = "uefi"
    disk_bus: Literal["virtio", "scsi", "sata", "nvme", "ide"] = "virtio"
    nic_model: Literal["virtio", "e1000e", "rtl8139", "vmxnet3"] = "virtio"
    virtio_win_iso: ExpandedPath | None = None


class WorkspaceSettings(_Section):
    # VMs are run by libvirt and QEMU: closing KVM Studio leaves them running
    # unless asked otherwise.
    on_close: Literal["keep", "ask", "suspend", "shutdown"] = "keep"
    # Reminder that VMs keep running when KVM Studio closes or changes mode.
    close_reminder: bool = True


VmPointer = Literal["dot", "disc", "arrow", "cross", "circle", "none"]
VmMouse = Literal["free", "locked"]


class UiSettings(_Section):
    theme: Literal["system", "light", "dark"] = "system"
    # English unless French is chosen; the desktop language is not looked at.
    language: Literal["en", "fr"] = "en"
    # How the window is drawn on Windows. "auto": OpenGL with an NVIDIA card, where
    # Direct3D leaves black squares; what Qt chooses otherwise.
    rendering: Literal["auto", "opengl", "software"] = "auto"
    # Name of the units: GB or GiB, both counted in 1024.
    size_units: Literal["gb", "gib"] = "gb"
    # Bar of the open VM tabs above the console.
    vm_tabs: bool = False
    # Bar over the console of a VM that has no copy and paste.
    clipboard_notice: bool = True
    # Tutorial of a window, the first time it is opened.
    tutorials: bool = True
    # Pointer over the console of a VM that draws its own, or of every VM.
    vm_pointer: VmPointer = "dot"
    vm_pointer_always: bool = False
    # Whether a click in a console keeps the mouse there until Ctrl+Alt.
    vm_mouse: VmMouse = "free"

    @field_validator("language", mode="before")
    @classmethod
    def _former_system(cls, value: object) -> object:
        # "system" (versions before 1.0.0) followed the desktop: now English.
        return "en" if value == "system" else value


class MemorySettings(_Section):
    # Warning when the running VMs hold more host memory than this; None: never.
    limit_gb: float | None = Field(default=None, gt=0, le=65536)


MODIFIER_KEYS = ("Ctrl", "Alt", "Shift", "Win")
# Keys a hotkey ends with; the interface knows the keysym and the code of each.
FINAL_KEYS = frozenset(
    [chr(c) for c in range(ord("A"), ord("Z") + 1)]
    + [str(d) for d in range(10)]
    + [f"F{n}" for n in range(1, 13)]
    + [
        "Delete", "Escape", "Tab", "Enter", "Backspace", "Space", "PrintScreen", "Insert",
        "Home", "End", "PageUp", "PageDown", "Up", "Down", "Left", "Right", "Pause",
    ]
)  # fmt: skip


class Hotkey(_Section):
    """A key combination sent to the guest (Send Key). An empty name shows the keys."""

    name: str = Field(default="", max_length=60)
    keys: list[str] = Field(min_length=1, max_length=5)

    @field_validator("keys")
    @classmethod
    def _keys(cls, keys: list[str]) -> list[str]:
        *modifiers, last = keys
        if len(set(modifiers)) != len(modifiers) or any(k not in MODIFIER_KEYS for k in modifiers):
            raise ValueError("modifiers first, each once: Ctrl, Alt, Shift, Win")
        if last not in FINAL_KEYS and (last not in MODIFIER_KEYS or last in modifiers):
            raise ValueError(f"unknown key: {last}")
        return keys


class UpdateSettings(_Section):
    # Ask the page of the project, at each start, whether a newer version exists.
    check: bool = True


class Config(_Section):
    interface: InterfaceSettings = Field(default_factory=InterfaceSettings)
    web: WebSettings = Field(default_factory=WebSettings)
    libvirt: LibvirtSettings = Field(default_factory=LibvirtSettings)
    storage: StorageSettings = Field(default_factory=StorageSettings)
    iso_libraries: list[IsoLibrary] = Field(default_factory=list)
    defaults: DefaultsSettings = Field(default_factory=DefaultsSettings)
    workspace: WorkspaceSettings = Field(default_factory=WorkspaceSettings)
    ui: UiSettings = Field(default_factory=UiSettings)
    memory: MemorySettings = Field(default_factory=MemorySettings)
    updates: UpdateSettings = Field(default_factory=UpdateSettings)
    # Send Key list; None keeps the combinations the interface ships with.
    hotkeys: list[Hotkey] | None = Field(default=None, max_length=50)


class ConfigError(Exception):
    pass


def config_dir() -> Path:
    if sys.platform == "win32":
        return Path(os.environ["APPDATA"]) / "kvm-studio"
    # The XDG spec says relative values must be ignored.
    xdg = os.environ.get("XDG_CONFIG_HOME", "")
    base = Path(xdg) if os.path.isabs(xdg) else Path.home() / ".config"
    return base / "kvm-studio"


def state_dir() -> Path:
    """What belongs to this computer and not to the person's settings (Windows)."""
    if sys.platform == "win32":
        return Path(os.environ["LOCALAPPDATA"]) / "kvm-studio"
    xdg = os.environ.get("XDG_STATE_HOME", "")
    return (Path(xdg) if os.path.isabs(xdg) else Path.home() / ".local/state") / "kvm-studio"


def default_config_path() -> Path:
    return config_dir() / "config.toml"


OLD_DEFAULT_PORT = 8765


def load_config(path: Path | None = None) -> Config:
    """Load the configuration file, or return defaults when it does not exist."""
    path = path or default_config_path()
    if not path.exists():
        return Config()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    # Dropped keys: ISO images come from [[iso_libraries]] only.
    storage = data.get("storage")
    if isinstance(storage, dict):
        storage.pop("default_iso_folder", None)
    # Former default port, written by versions that saved every value.
    web = data.get("web")
    if isinstance(web, dict) and web.get("port") == OLD_DEFAULT_PORT:
        web.pop("port")
    try:
        return Config.model_validate(data)
    except ValidationError as exc:
        lines = [f"{path}: invalid configuration"]
        for err in exc.errors():
            where = ".".join(str(part) for part in err["loc"])
            lines.append(f"  {where}: {err['msg']}")
        raise ConfigError("\n".join(lines)) from exc


HEADER = """\
# KVM Studio configuration, written by the Preferences screen.
# Every key is optional; see config.example.toml for the full list.
"""


def save_config(config: Config, path: Path | None = None) -> Path:
    """Write the configuration atomically, readable by the user only.

    Only values that differ from the defaults are written, so a default
    changed in a later version applies to everyone who never touched it.
    """
    path = path or default_config_path()
    dumped = config.model_dump(mode="json", exclude_none=True, exclude_defaults=True)
    data = {key: value for key, value in dumped.items() if value not in ({}, [])}
    write_private(path, (HEADER + "\n" + tomli_w.dumps(data)).encode())
    return path
