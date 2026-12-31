"""VM settings, Options tab: general, power, firmware and boot, isolation (F-55, F-61).

Everything is written to the persistent definition (inactive XML). Firmware,
Secure Boot and TPM changes need the VM powered off; the others apply at the
next start of a running VM.
"""

from __future__ import annotations

import os
import threading
from dataclasses import replace
from pathlib import Path
from typing import get_args

import libvirt
from lxml import etree

from ..errors import Conflict, Invalid, Unsupported
from ..profiles import PROFILES, VideoModel
from ..types import (
    BootDevice,
    BootKind,
    Options,
    OptionsChange,
)
from .connection import LibvirtConnection
from .console import has_serial
from .metadata import metadata_values, set_metadata
from .xml import family
from .xml.devices import SPICE_AGENT_PORT, vdagent_channel

_PARSER = etree.XMLParser(resolve_entities=False, remove_blank_text=True)


# A disk holding more than this is taken as an installed system.
INSTALLED_BYTES = 256 * 1024 * 1024
# Set when the UEFI variables must be rebuilt from the right template at the
# next start (Secure Boot turned on or off).
RESET_NVRAM_KEY = "reset-nvram"


def _parse(xml: str) -> etree._Element:
    return etree.fromstring(xml.encode(), parser=_PARSER)


def _file_name(path: str | None) -> str:
    return path.rsplit("/", 1)[-1] if path else ""


def _device_id(el: etree._Element) -> tuple[BootKind, str, str] | None:
    if el.tag == "disk":
        target = el.find("target")
        if target is None or el.get("device", "disk") not in ("disk", "cdrom"):
            return None
        source = el.find("source")
        path = (source.get("file") or source.get("dev")) if source is not None else None
        kind: BootKind = "cdrom" if el.get("device") == "cdrom" else "disk"
        return kind, target.get("dev", ""), _file_name(path)
    if el.tag == "interface":
        mac = el.find("mac")
        source = el.find("source")
        detail = (source.get("network") or source.get("bridge") or "") if source is not None else ""
        return ("nic", mac.get("address", ""), detail) if mac is not None else None
    return None


def _bootable(root: etree._Element) -> list[tuple[etree._Element, tuple[BootKind, str, str]]]:
    devices = root.find("devices")
    if devices is None:
        return []
    found = ((el, _device_id(el)) for el in devices if el.tag in ("disk", "interface"))
    return [(el, ident) for el, ident in found if ident is not None]


def boot_devices(root: etree._Element) -> list[BootDevice]:
    """Bootable devices in boot order: the enabled ones first."""
    items = []
    for index, (el, ident) in enumerate(_bootable(root)):
        boot = el.find("boot")
        order = int(boot.get("order", "0")) if boot is not None else 0
        items.append((order, index, BootDevice(ident[0], ident[1], ident[2], order > 0)))
    per_device = any(order for order, _, _ in items)
    if not per_device:
        # Old style <os><boot dev=.../>: the first device of each kind, in that order.
        legacy = [b.get("dev") for b in root.iterfind("os/boot")]
        kinds = {"hd": "disk", "cdrom": "cdrom", "network": "nic"}
        ranks = {kinds[d]: n + 1 for n, d in enumerate(legacy) if d in kinds}
        seen: set[str] = set()
        rebuilt = []
        for _, index, dev in items:
            rank = ranks.get(dev.kind, 0) if dev.kind not in seen else 0
            seen.add(dev.kind)
            rebuilt.append((rank, index, BootDevice(dev.kind, dev.id, dev.detail, rank > 0)))
        items = rebuilt
    enabled = sorted((o, i, d) for o, i, d in items if o > 0)
    disabled = [(o, i, d) for o, i, d in items if o == 0]
    return [d for _, _, d in enabled + disabled]


def _clipboard(root: etree._Element) -> bool:
    channel = root.find("devices/channel[@type='qemu-vdagent']")
    if channel is None:
        return False
    clip = channel.find("source/clipboard")
    return clip is not None and clip.get("copypaste") == "yes"


def _video(root: etree._Element) -> str:
    model = root.find("devices/video/model")
    return model.get("type", "") if model is not None else ""


def _set_video(root: etree._Element, wanted: str) -> None:
    """The other model at the same place, without the memory sizes of the former one."""
    devices = root.find("devices")
    if devices is None:  # libvirt always writes it
        return
    video = devices.find("video")
    if video is None:
        video = etree.SubElement(devices, "video")
    for el in (*video.findall("model"), *video.findall("driver")):
        video.remove(el)
    model = etree.Element("model", type=wanted)
    if wanted != "none":
        model.set("heads", "1")
        model.set("primary", "yes")
    video.insert(0, model)


def _video_models(c: libvirt.virConnect) -> list[VideoModel]:
    """What this QEMU emulates; the two it always had when libvirt does not say."""
    try:
        caps = _parse(c.getDomainCapabilities(None, "x86_64", "q35", "kvm", 0))
    except libvirt.libvirtError:
        return ["virtio", "bochs"]
    known = {v.text for v in caps.iterfind("devices/video/enum[@name='modelType']/value")}
    return [model for model in get_args(VideoModel) if model in known] or ["virtio", "bochs"]


def _set_serial(root: etree._Element, wanted: bool) -> None:
    devices = root.find("devices")
    if devices is None:  # libvirt always writes it
        return
    for el in (*devices.findall("serial"), *devices.findall("console")):
        devices.remove(el)
    if wanted:
        etree.SubElement(devices, "serial", type="pty")


def _installed(root: etree._Element) -> bool:
    for disk in root.iterfind("devices/disk[@device='disk']"):
        source = disk.find("source")
        path = (source.get("file") or source.get("dev")) if source is not None else None
        if not path:
            continue
        try:
            if os.stat(path).st_blocks * 512 > INSTALLED_BYTES:
                return True
        except FileNotFoundError:
            continue
        except OSError:
            # Not readable from here (another owner): assume a system is there.
            return True
    return False


def read(xml: str, *, active: bool, autostart: bool) -> Options:
    root = _parse(xml)
    meta = metadata_values(xml)
    os_el = root.find("os")
    loader = os_el.find("loader") if os_el is not None else None
    uefi = os_el is not None and (
        os_el.get("firmware") == "efi" or (loader is not None and loader.get("type") == "pflash")
    )
    secure = False
    if os_el is not None and uefi:
        feature = os_el.find("firmware/feature[@name='secure-boot']")
        secure = (feature is not None and feature.get("enabled") == "yes") or (
            loader is not None and loader.get("secure") == "yes"
        )
    menu = os_el.find("bootmenu") if os_el is not None else None
    profile = meta.get("profile") or None
    return Options(
        name=root.findtext("name", ""),
        profile=profile if profile in PROFILES else None,
        active=active,
        installed=_installed(root),
        autostart=autostart,
        on_reboot=root.findtext("on_reboot", "restart"),
        on_crash=root.findtext("on_crash", "destroy"),
        firmware="uefi" if uefi else "bios",
        secure_boot=secure,
        tpm=root.find("devices/tpm") is not None,
        boot_menu=menu is not None and menu.get("enable") == "yes",
        boot=boot_devices(root),
        clipboard=_clipboard(root),
        video=_video(root),
        serial=has_serial(xml),
        reset_nvram_pending=meta.get(RESET_NVRAM_KEY) == "yes",
        notes=root.findtext("description", ""),
    )


def get(conn: LibvirtConnection, uuid: str) -> Options:
    def op(c: libvirt.virConnect) -> Options:
        dom = c.lookupByUUIDString(uuid)
        found = read(
            dom.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE),
            active=bool(dom.isActive()),
            autostart=bool(dom.autostart()),
        )
        return replace(found, video_models=_video_models(c))

    return conn.run(op)


# Editing


def _set_text(root: etree._Element, tag: str, value: str, before: str) -> None:
    el = root.find(tag)
    if el is None:
        el = etree.Element(tag)
        anchor = root.find(before)
        if anchor is not None:
            anchor.addprevious(el)
        else:
            root.append(el)
    el.text = value


def _os(root: etree._Element) -> etree._Element:
    os_el = root.find("os")
    if os_el is None:
        raise Conflict("options.no_os", "The definition has no <os> element")
    return os_el


def _insert_os_child(os_el: etree._Element, el: etree._Element) -> None:
    """Keep libvirt's order: type, firmware, loader, nvram, then boot entries."""
    after = None
    for tag in ("type", "firmware", "loader", "nvram"):
        if (found := os_el.find(tag)) is not None:
            after = found
        if tag == el.tag:
            break
    if after is not None:
        after.addnext(el)
    else:
        os_el.insert(0, el)


def _forget_firmware_paths(os_el: etree._Element) -> None:
    """Let libvirt pick the firmware files again from the requested features."""
    loader = os_el.find("loader")
    if loader is not None:
        os_el.remove(loader)
    nvram = os_el.find("nvram")
    if nvram is not None:
        for attr in ("template", "templateFormat", "format"):
            nvram.attrib.pop(attr, "")


def _set_uefi(root: etree._Element, secure: bool, nvram: str | None) -> None:
    os_el = _os(root)
    os_el.set("firmware", "efi")
    firmware = os_el.find("firmware")
    if firmware is None:
        firmware = etree.Element("firmware")
        _insert_os_child(os_el, firmware)
    for child in list(firmware):
        firmware.remove(child)
    value = "yes" if secure else "no"
    etree.SubElement(firmware, "feature", enabled=value, name="enrolled-keys")
    etree.SubElement(firmware, "feature", enabled=value, name="secure-boot")
    _forget_firmware_paths(os_el)
    if secure:
        loader = etree.Element("loader", secure="yes")
        _insert_os_child(os_el, loader)
    if os_el.find("nvram") is None and nvram:
        el = etree.Element("nvram")
        el.text = nvram
        _insert_os_child(os_el, el)
    features = family.features_element(root)
    smm = features.find("smm")
    if secure and smm is None:
        etree.SubElement(features, "smm", state="on")


def _set_bios(root: etree._Element) -> None:
    os_el = _os(root)
    os_el.attrib.pop("firmware", "")
    for tag in ("firmware", "loader", "nvram"):
        if (el := os_el.find(tag)) is not None:
            os_el.remove(el)


def _set_tpm(root: etree._Element, on: bool) -> None:
    devices = root.find("devices")
    if devices is None:
        return
    current = devices.find("tpm")
    if on and current is None:
        tpm = etree.SubElement(devices, "tpm", model="tpm-crb")
        etree.SubElement(tpm, "backend", type="emulator", version="2.0")
    elif not on and current is not None:
        devices.remove(current)


def _set_boot(root: etree._Element, order: list[tuple[BootKind, str, bool]]) -> None:
    os_el = _os(root)
    by_id = {(kind, name): el for el, (kind, name, _) in _bootable(root)}
    if sorted(by_id) != sorted((k, i) for k, i, _ in order):
        raise Conflict("options.boot_devices_changed", "The devices changed meanwhile")
    # Per-device boot order cannot be mixed with <os><boot dev=.../>.
    for el in os_el.findall("boot"):
        os_el.remove(el)
    for el in by_id.values():
        for boot in el.findall("boot"):
            el.remove(boot)
    rank = 0
    for kind, name, enabled in order:
        if enabled:
            rank += 1
            etree.SubElement(by_id[(kind, name)], "boot", order=str(rank))


def disk_before_cd(root: etree._Element) -> list[tuple[BootKind, str, bool]] | None:
    """The boot order with the first disk ahead, when a CD with a disc boots first."""
    devices = boot_devices(root)
    enabled = [d for d in devices if d.enabled]
    if not enabled or enabled[0].kind != "cdrom" or not enabled[0].detail:
        return None
    disk = next((d for d in enabled if d.kind == "disk"), None) or next(
        (d for d in devices if d.kind == "disk"), None
    )
    if disk is None:
        return None
    rest = [d for d in devices if d is not disk]
    return [("disk", disk.id, True), *((d.kind, d.id, d.enabled) for d in rest)]


# A guest reset can come as two events: one at a time, the second finds the disk first.
_reboot_lock = threading.Lock()


def after_install_reboot(conn: LibvirtConnection, uuid: str) -> bool:
    """Called when a guest reboots: the CD it started from goes behind the disk.

    A guest that started on a CD placed first boots it again at each reset,
    the firmware keeping the order it read at power on. When it reboots, the
    installer is done: the first disk moves ahead of the CD, which stays in
    its drive and second in the boot order, and the VM starts again so that
    it comes up on the installed system. Returns True when that happened.
    """

    def op(c: libvirt.virConnect) -> bool:
        dom = c.lookupByUUIDString(uuid)
        if not dom.isPersistent() or disk_before_cd(_parse(dom.XMLDesc(0))) is None:
            return False
        root = _parse(dom.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE))
        order = disk_before_cd(root)
        if order is not None:
            _set_boot(root, order)
            dom = c.defineXML(etree.tostring(root).decode())
        # Graceful: QEMU flushes the disks before it exits.
        dom.destroyFlags(libvirt.VIR_DOMAIN_DESTROY_GRACEFUL)
        dom.createWithFlags(start_flags(dom.XMLDesc(0)))
        started(dom)
        return True

    with _reboot_lock:
        return conn.run(op)


def _set_boot_menu(root: etree._Element, on: bool) -> None:
    os_el = _os(root)
    menu = os_el.find("bootmenu")
    if menu is None:
        menu = etree.SubElement(os_el, "bootmenu")
    menu.attrib.clear()
    menu.set("enable", "yes" if on else "no")
    if on:
        menu.set("timeout", "3000")


def _set_clipboard(root: etree._Element, on: bool) -> None:
    devices = root.find("devices")
    if devices is None:
        return
    channel = devices.find("channel[@type='qemu-vdagent']")
    if channel is None:
        if not on:
            return
        for other in devices.findall("channel"):
            target = other.find("target")
            if target is not None and target.get("name") == SPICE_AGENT_PORT:
                devices.remove(other)
        devices.append(vdagent_channel())
        return
    source = channel.find("source")
    if source is None:
        source = etree.SubElement(channel, "source")
    clip = source.find("clipboard")
    if clip is None:
        clip = etree.SubElement(source, "clipboard")
    clip.set("copypaste", "yes" if on else "no")


def _nvram_for(root: etree._Element, dom: libvirt.virDomain) -> str | None:
    """New UEFI variables next to the first disk, as at creation (spec 6.1.1)."""
    for disk in root.iterfind("devices/disk[@device='disk']"):
        source = disk.find("source")
        path = source.get("file") if source is not None else None
        if path:
            return str(Path(path).parent / f"{dom.name()}_VARS.fd")
    return None


def update(conn: LibvirtConnection, uuid: str, change: OptionsChange) -> bool:
    """Apply the change; returns True when a running VM gets it at next start."""
    if change.nested is not None:
        raise Unsupported("options.nested_unsupported", "Not a setting of this computer")

    def op(c: libvirt.virConnect) -> bool:
        dom = c.lookupByUUIDString(uuid)
        active = bool(dom.isActive())
        xml = dom.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE)
        root = _parse(xml)
        now = read(xml, active=active, autostart=bool(dom.autostart()))

        firmware = change.firmware or now.firmware
        secure = change.secure_boot if change.secure_boot is not None else now.secure_boot
        if firmware == "bios":
            secure = False
        firmware_changed = firmware != now.firmware
        secure_changed = secure != now.secure_boot
        tpm_changed = change.tpm is not None and change.tpm != now.tpm
        video_changed = change.video is not None and change.video != now.video
        if (firmware_changed or secure_changed or tpm_changed or video_changed) and active:
            raise Conflict("options.must_be_off", "Power off the virtual machine to change this")
        if video_changed and change.video not in _video_models(c):
            raise Unsupported("options.video_unsupported", "This QEMU has no such graphics card")
        serial_changed = change.serial is not None and change.serial != now.serial
        risky = firmware_changed or (tpm_changed and not change.tpm)
        if risky and now.installed and not change.confirmed:
            raise Conflict(
                "options.confirm", "This change may stop the installed system from starting"
            )
        if change.profile is not None and change.profile not in PROFILES:
            raise Invalid("options.unknown_profile", "Unknown guest system")
        family_changed = False
        if change.profile is not None and change.profile != now.profile:
            # A VM that was created under the wrong guest system never received its
            # enlightenments or its clock; saying what it runs has to fix that.
            family_changed = family.apply(root, PROFILES[change.profile].family)

        if firmware_changed and firmware == "bios":
            _set_bios(root)
        elif firmware_changed or secure_changed:
            _set_uefi(root, secure, _nvram_for(root, dom))
        if change.tpm is not None and tpm_changed:
            _set_tpm(root, change.tpm)
        if change.video is not None and video_changed:
            _set_video(root, change.video)
        if change.serial is not None and serial_changed:
            _set_serial(root, change.serial)
        if change.on_reboot is not None:
            _set_text(root, "on_reboot", change.on_reboot, before="on_crash")
        if change.on_crash is not None:
            _set_text(root, "on_crash", change.on_crash, before="devices")
        if change.boot is not None:
            _set_boot(root, change.boot)
        if change.boot_menu is not None:
            _set_boot_menu(root, change.boot_menu)
        if change.clipboard is not None and change.clipboard != now.clipboard:
            _set_clipboard(root, change.clipboard)

        defined = c.defineXML(etree.tostring(root).decode())
        if change.autostart is not None and change.autostart != now.autostart:
            defined.setAutostart(1 if change.autostart else 0)
        values: dict[str, str] = {}
        if change.profile is not None:
            values["profile"] = change.profile
        if (secure_changed and firmware == "uefi") or (firmware_changed and firmware == "uefi"):
            # Variables built from the other template keep the previous keys.
            values[RESET_NVRAM_KEY] = "yes"
        elif firmware_changed:
            values[RESET_NVRAM_KEY] = ""
        if values:
            set_metadata(defined, **values)
        config_only = (
            family_changed
            or serial_changed
            or any(
                v is not None
                for v in (
                    change.on_reboot,
                    change.on_crash,
                    change.boot,
                    change.boot_menu,
                    change.clipboard,
                )
            )
        )
        return active and config_only

    return conn.run(op)


def start_flags(xml: str) -> int:
    """Flags for virDomainCreateWithFlags: rebuild the UEFI variables when asked."""
    if metadata_values(xml).get(RESET_NVRAM_KEY) == "yes":
        return int(getattr(libvirt, "VIR_DOMAIN_START_RESET_NVRAM", 32))
    return 0


def started(dom: libvirt.virDomain) -> None:
    """Forget the pending NVRAM reset once the VM started with it."""
    if metadata_values(dom.XMLDesc(0)).get(RESET_NVRAM_KEY):
        set_metadata(dom, **{RESET_NVRAM_KEY: ""})
