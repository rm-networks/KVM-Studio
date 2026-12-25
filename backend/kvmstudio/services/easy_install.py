"""Easy Install: a VM whose system installs itself (F-26).

Apart from the assistant, which stays as it is. The answers go on a small CD of
their own, next to the image of the system, which is only read. The installer
powers the VM off when it is done: the CDs are then taken out, the answers
deleted since they hold the password, and the VM started.

What waits for that is the files themselves, named after the VM: an
installation goes on, and is finished, whether KVM Studio stays open or not.
"""

from __future__ import annotations

import contextlib
import re
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from uuid import UUID

from .. import rules
from ..backend import Backend, BackendError, NotFound
from ..backend.common import tools_cd
from ..backend.types import WINDOWS_INSTALLER, DirectBoot, NewVm
from ..config import Config
from ..errors import ApiException
from ..paths import confine
from . import answers as files
from .answers import Answers
from .install_media import LINUX, Media, read_media

CHECK_S = 10
_NAME = re.compile(r"^install-([0-9a-f-]{36})\.(iso|vmlinuz|initrd)$")
# Windows waits for a key before it starts from its CD, for five seconds, some
# time after the VM is on.
KEY_S, KEY_EVERY_S = 25.0, 1.0

# Made, and not started yet: not to be taken for one that is over.
_starting: set[str] = set()
_lock = threading.Lock()


def media(config: Config, iso: str) -> Media:
    path = confine(iso, config)
    rules.iso_from_a_library(path, config, iso)
    return read_media(path)


def usual_edition(found: Media) -> int:
    """The one to take when nobody chooses: with a desktop, and that can join a domain."""
    for wanted in ("Desktop Experience", " Pro", " Professionnel"):
        for edition in found.editions:
            if edition.name.endswith((wanted, f"({wanted})")):
                return edition.index
    return found.editions[0].index if found.editions else 1


def create(backend: Backend, config: Config, vm: NewVm, answers: Answers) -> str:
    """Makes the VM and starts its installation."""
    if vm.iso is None:
        raise ApiException(422, "easy.unknown_media", "an installation image is needed")
    found = media(config, vm.iso)
    windows = found.system not in LINUX
    if found.system == "fedora" and not vm.nics:
        raise ApiException(422, "easy.needs_network", "Fedora is installed from its mirrors")
    answers = replace(answers, uefi=vm.uefi)
    if windows:
        edition = next((e for e in found.editions if e.index == answers.edition), None)
        if edition is None:
            raise ApiException(422, "easy.bad_edition", f"no edition {answers.edition}")
        answers = replace(answers, media_language=edition.language)
    if found.system == "windows11" and not (vm.uefi and vm.tpm):
        raise ApiException(422, "easy.needs_tpm", "Windows 11 needs UEFI and a TPM")
    files.check(answers, found.system)
    folder = tools_cd.tools_dir(config)
    folder.mkdir(parents=True, exist_ok=True)

    with _lock:
        uuid = backend.creation.create(config, replace(vm, start=False))
        _starting.add(uuid)
    try:
        if found.system != "debian":
            cd = folder / f"install-{uuid}.iso"
            _write_cd(config, answers, found, cd)
            backend.hardware.add_cdrom(uuid, str(cd))
        if windows:
            backend.vms.power(uuid, "start")
            threading.Thread(
                target=_press_enter, args=(backend, uuid), name="easy-install", daemon=True
            ).start()
        else:
            boot = _linux_kernel(Path(vm.iso), found, folder, uuid)
            if found.system == "debian":
                # Its installer reads no other CD than its own: they go in its memory.
                text = files.debian(answers, network=bool(vm.nics))
                files.add_to_initrd(boot.initrd, "preseed.cfg", text)
            backend.vms.first_start(uuid, boot)
    except BaseException:
        # The VM stays, as when the assistant cannot start one: it can be seen, and deleted.
        with contextlib.suppress(BackendError):
            _eject(backend, uuid, folder)
        _forget(uuid, folder)
        raise
    finally:
        _starting.discard(uuid)
    return uuid


def _write_cd(config: Config, answers: Answers, found: Media, dest: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="kvmstudio-install-") as folder:
        content = Path(folder) / "cd"
        content.mkdir()
        if found.system == "ubuntu":
            made, label = files.ubuntu(answers), "CIDATA"
        elif found.system == "fedora":
            made, label = files.fedora(answers), files.FEDORA_LABEL
        else:
            made = files.windows(answers, server=found.system == "windows-server")
            label = "KS_INSTALL"
            state, virtio = tools_cd.virtio_iso(config)
            if state == "ok" and virtio is not None:
                tools_cd.extract_installer(virtio, content / WINDOWS_INSTALLER)
        for name, text in made.items():
            (content / name).write_text(text, encoding="utf-8", newline="")
        # The password is in it: for this account only, and QEMU, which libvirt lets in.
        dest.touch(mode=0o600)
        tools_cd.write_cd(content, label, dest)
        dest.chmod(0o600)


def has_tools(config: Config) -> bool:
    """Whether the guest tools of Windows can go on the CD."""
    return tools_cd.virtio_iso(config)[0] == "ok"


# Where the kernel and its memory are on the image, and what the kernel is told.
_BOOT = {
    "ubuntu": ("casper/vmlinuz", "casper/initrd", "autoinstall"),
    "debian": ("install.amd/vmlinuz", "install.amd/initrd.gz", "priority=critical quiet"),
    "fedora": (
        "images/pxeboot/vmlinuz",
        "images/pxeboot/initrd.img",
        "inst.stage2=hd:LABEL={label} inst.ks=hd:LABEL=" + files.FEDORA_LABEL + ":/ks.cfg quiet",
    ),
}


def _linux_kernel(iso: Path, found: Media, folder: Path, uuid: str) -> DirectBoot:
    """Their installers only start without a question when their command line says so."""
    kernel, initrd = (folder / f"install-{uuid}.{kind}" for kind in ("vmlinuz", "initrd"))
    kernel_at, initrd_at, line = _BOOT[found.system]
    tools_cd.extract(iso, kernel_at, kernel)
    tools_cd.extract(iso, initrd_at, initrd)
    return DirectBoot(kernel, initrd, line.format(label=found.label))


def _press_enter(backend: Backend, uuid: str) -> None:
    end = time.monotonic() + KEY_S
    with contextlib.suppress(BackendError):
        while time.monotonic() < end:
            time.sleep(KEY_EVERY_S)
            backend.vms.press_enter(uuid)


def _waiting(folder: Path) -> set[str]:
    try:
        names = [_NAME.match(path.name) for path in folder.iterdir()]
    except OSError:
        return set()
    return {found[1] for found in names if found}


def installing(config: Config) -> set[str]:
    """The VMs whose installation is not over."""
    try:
        return _waiting(tools_cd.tools_dir(config))
    except ApiException:
        return set()


def finish(backend: Backend, config: Config, tell: Callable[[str], None]) -> None:
    """Ends the installations that are over: one whose VM is off, or gone."""
    uuids = installing(config)
    if not uuids:
        return
    folder = tools_cd.tools_dir(config)
    states = {vm.uuid: vm.state for vm in backend.vms.summaries()}
    for uuid in uuids:
        with _lock:
            if uuid in _starting or states.get(uuid, "shutoff") != "shutoff":
                continue
        done = False
        if uuid in states:
            try:
                done = backend.vms.ended_by_itself(uuid)
                _eject(backend, uuid, folder)
            except NotFound:
                pass  # deleted meanwhile
            except BackendError:
                continue  # its CD would be missing at its next start: later, then
        _forget(uuid, folder)
        # Stopped from outside: whoever did it starts it again.
        if done:
            with contextlib.suppress(BackendError):
                backend.vms.power(uuid, "start")
        tell(uuid)


def _eject(backend: Backend, uuid: str, folder: Path) -> None:
    """Takes out the CDs of the installation."""
    ours = str(folder / f"install-{uuid}.iso")
    linux = (folder / f"install-{uuid}.initrd").exists()
    drives = backend.isos.cdroms(uuid)
    if linux or any(d.path == ours for d in drives):
        for drive in drives:
            if drive.path == ours:
                backend.hardware.remove_cdrom(uuid, drive.target)
            elif drive.path:
                backend.hardware.set_media(uuid, drive.target, None)


def _forget(uuid: str, folder: Path) -> None:
    """Deletes the answers, and what came with them."""
    UUID(uuid)
    for kind in ("vmlinuz", "initrd", "iso"):
        (folder / f"install-{uuid}.{kind}").unlink(missing_ok=True)
