"""The Options tab of a VM: general, power, firmware and boot, isolation."""

from __future__ import annotations

import os
import threading
from pathlib import Path

from ..errors import Conflict, Invalid, Unsupported
from ..profiles import PROFILES
from ..types import BootDevice, BootKind, Options, OptionsChange
from . import kept_state
from .command import VIDEO_DEVICES
from .runtime import Runtime
from .store import Machine, Store

# A disk holding more than this is taken as an installed system.
INSTALLED_BYTES = 256 * 1024 * 1024


def boot_devices(machine: Machine) -> list[BootDevice]:
    """Every bootable device, the enabled ones first and in order."""
    known: dict[tuple[BootKind, str], str] = {}
    for disk in machine.disks:
        known[(disk.device, disk.target)] = Path(disk.path).name if disk.path else ""
    for card in machine.nics:
        known[("nic", card.mac)] = card.network
    enabled = [ident for ident in machine.boot if ident in known]
    return [BootDevice(k, i, known[(k, i)], True) for k, i in enabled] + [
        BootDevice(k, i, detail, False) for (k, i), detail in known.items() if (k, i) not in enabled
    ]


def _installed(machine: Machine) -> bool:
    for disk in machine.drives("disk"):
        try:
            if disk.path and os.stat(disk.path).st_size > INSTALLED_BYTES:
                # A raw image has its full size from the start: taken as installed,
                # which only means one more question before a risky change.
                return True
        except OSError:
            continue
    return False


class OptionsOf:
    def __init__(self, store: Store, runtime: Runtime) -> None:
        self._store = store
        self._runtime = runtime
        # Two events for one reset: the second finds the disk first.
        self._reboot_lock = threading.Lock()

    def get(self, uuid: str) -> Options:
        machine = self._store.get(uuid)
        profile = machine.metadata.get("profile")
        return Options(
            name=machine.name,
            profile=profile if profile in PROFILES else None,
            active=self._runtime.active(uuid),
            installed=_installed(machine),
            autostart=machine.autostart,
            on_reboot=machine.on_reboot,
            on_crash=machine.on_crash,
            firmware="uefi" if machine.nvram is not None else "bios",
            secure_boot=machine.secure_boot,
            tpm=machine.tpm is not None,
            boot_menu=machine.boot_menu,
            boot=boot_devices(machine),
            clipboard=machine.clipboard,
            video=machine.video,
            video_models=["virtio", "bochs"],
            serial=machine.serial,
            nested=machine.nested,
            notes=machine.notes,
        )

    def update(self, uuid: str, change: OptionsChange) -> bool:
        now = self.get(uuid)
        if change.profile is not None and change.profile not in PROFILES:
            raise Invalid("options.unknown_profile", "Unknown guest system")
        firmware = change.firmware or now.firmware
        secure = change.secure_boot if change.secure_boot is not None else now.secure_boot
        secure = secure and firmware == "uefi"
        variables_change = (firmware, secure) != (now.firmware, now.secure_boot)
        tpm = change.tpm if change.tpm is not None else now.tpm
        video = change.video or now.video
        if video != now.video and video not in VIDEO_DEVICES:
            raise Unsupported("options.video_unsupported", "This QEMU has no such graphics card")
        if variables_change or tpm != now.tpm or video != now.video:
            if now.active:
                raise Conflict(
                    "options.must_be_off", "Power off the virtual machine to change this"
                )
            self._runtime.not_suspended(uuid)
            risky = firmware != now.firmware or (now.tpm and not tpm)
            if risky and now.installed and not change.confirmed:
                raise Conflict(
                    "options.confirm", "This change may stop the installed system from starting"
                )
        with self._store.edit(uuid) as machine:
            if variables_change:
                machine.secure_boot = secure
                name = kept_state.variables_name(machine.name, secure_boot=secure)
                machine.nvram = _beside_disk(machine, name) if firmware == "uefi" else None
            if tpm != now.tpm:
                name = kept_state.tpm_name(machine.name)
                machine.tpm = _beside_disk(machine, name) if tpm else None
            machine.video = video
            if change.boot is not None:
                known = {(d.kind, d.id) for d in boot_devices(machine)}
                if known != {(k, i) for k, i, _on in change.boot}:
                    raise Conflict("options.boot_devices_changed", "The devices changed meanwhile")
                machine.boot = [(k, i) for k, i, on in change.boot if on]
            if change.profile is not None:
                machine.metadata["profile"] = change.profile
            if change.autostart is not None:
                machine.autostart = change.autostart
            if change.on_reboot is not None:
                machine.on_reboot = change.on_reboot
            if change.on_crash is not None:
                machine.on_crash = change.on_crash
            if change.boot_menu is not None:
                machine.boot_menu = change.boot_menu
            if change.clipboard is not None:
                machine.clipboard = change.clipboard
            if change.serial is not None:
                machine.serial = change.serial
            if change.nested is not None:
                machine.nested = change.nested
        waits = (change.profile, change.boot, change.on_reboot, change.on_crash,
                 change.boot_menu, change.clipboard, change.serial, change.nested)  # fmt: skip
        return now.active and any(v is not None for v in waits)

    def after_reboot(self, uuid: str) -> bool:
        """The end of an installation: the disk goes before the CD it started from.

        The firmware keeps the order it read at power on, so the VM is started
        again for it to come up on the installed system.
        """
        with self._reboot_lock:
            live = self._runtime.live(uuid)
            if live is None or _disk_first(live.machine) is None:
                return False
            with self._store.edit(uuid) as machine:
                machine.boot = _disk_first(machine) or machine.boot
            self._runtime.stop(uuid)
            self._runtime.start(self._store.get(uuid))
            return True


def _disk_first(machine: Machine) -> list[tuple[BootKind, str]] | None:
    """The boot order with the disk ahead, when a CD with a disc boots first."""
    devices = boot_devices(machine)
    if not devices or devices[0].kind != "cdrom" or not devices[0].enabled:
        return None
    disk = next((d for d in devices if d.kind == "disk"), None)
    if not devices[0].detail or disk is None:
        return None
    rest = [(d.kind, d.id) for d in devices if d.enabled and d is not disk]
    return [("disk", disk.id), *rest]


def _beside_disk(machine: Machine, name: str) -> str:
    disk = next((d for d in machine.drives("disk") if d.path), None)
    if disk is None or disk.path is None:
        raise Conflict(
            "options.no_folder", "Add a disk first: UEFI and the TPM keep their state beside it"
        )
    return str(Path(disk.path).parent / name)
