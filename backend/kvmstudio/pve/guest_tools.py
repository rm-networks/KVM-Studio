"""The guest tools of a VM of a Proxmox VE server: the CD of the local VMs, in its drive."""

from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path

from .. import __version__
from ..backend.common import tools_cd
from ..backend.types import GuestFamily, GuestToolsState
from ..config import Config
from ..errors import ApiException
from ..services.tasks import Task
from . import hardware, node, upload
from .client import PveClient
from .vms import RemoteVm, path_of, storages

_NAME = "kvmstudio-tools-"


def _drives(found: hardware.RemoteHardware) -> dict[str, str]:
    """The CD drives and what is in them."""
    return {d.key: d.volume for d in found.drives if d.kind == "cdrom"}


def _is_ours(volume: str) -> bool:
    return volume.partition("/")[2].startswith(_NAME)


def agent_responds(client: PveClient, vm: RemoteVm) -> bool:
    try:
        client.post(f"{path_of(vm)}/agent/ping", {})
    except ApiException as exc:
        if exc.code != "pve.refused":
            raise
        return False
    return True


def state(client: PveClient, vm: RemoteVm, config: Config) -> GuestToolsState:
    found = hardware.get(client, vm)
    family: GuestFamily | None = None
    if found.ostype.startswith("w"):  # win11, w2k8…
        family = "windows"
    elif found.ostype in ("l24", "l26"):
        family = "linux"
    virtio, iso = tools_cd.virtio_iso(config)
    running = vm.state == "running"
    return GuestToolsState(
        active=running,
        family=family,
        agent=running and agent_responds(client, vm),
        inserted=any(map(_is_ours, _drives(found).values())),
        virtio_win=str(iso) if iso else None,
        virtio_state=virtio,
        linux_command=tools_cd.LINUX_COMMAND,
    )


def _cd_on(client: PveClient, vm: RemoteVm, config: Config, family: GuestFamily) -> str:
    """The volume of the CD, sent unless the server already has this one."""
    if family not in ("windows", "linux"):
        raise ApiException(422, "guest.unsupported", f"no guest tools for {family} guests")
    virtio = tools_cd.checked_virtio_iso(config) if family == "windows" else None
    mark = __version__
    if virtio is not None:
        seen = virtio.stat()
        made_of = f"{virtio}{seen.st_size}{seen.st_mtime_ns}"
        mark += "-" + hashlib.sha256(made_of.encode()).hexdigest()[:8]
    name = f"{_NAME}{family}-{mark}.iso"
    places = [s.name for s in storages(client, vm.node) if "iso" in s.content]
    for image in node.files(client, vm.node):
        if image.name == name:
            return image.volume
    if not places:
        raise ApiException(409, "pve.no_iso_storage", vm.node)
    with tempfile.TemporaryDirectory(prefix="kvmstudio-tools-") as folder:
        cd = tools_cd.build_iso(family, Path(folder) / name, virtio)
        upload.check_room(client, vm.node, places[0], cd.stat().st_size)
        work = Task("", "guest_tools")
        return upload.send_file(client, work, vm.node, places[0], "iso", cd, lambda _part: None)


def insert(
    client: PveClient, vm: RemoteVm, config: Config, family: GuestFamily
) -> tuple[str, bool]:
    """The drive, and whether the VM has to be stopped and started to see it all."""
    volume = _cd_on(client, vm, config, family)
    found, running, restart = hardware.get(client, vm), vm.state == "running", False
    if not found.agent:
        hardware.change(client, vm, found.digest, hardware.OptionsChange(agent=True))
        found, restart = hardware.get(client, vm), running
    # What is in a drive stays there: only an empty one is taken.
    free = [key for key, held in _drives(found).items() if not held or _is_ours(held)]
    if free:
        hardware.set_media(client, vm, found.digest, free[0], volume)
        return free[0], restart
    return hardware.add_cdrom(client, vm, found.digest, volume), running


def eject(client: PveClient, vm: RemoteVm) -> list[str]:
    ours = [k for k, v in _drives(hardware.get(client, vm)).items() if _is_ours(v)]
    for key in ours:
        hardware.set_media(client, vm, hardware.get(client, vm).digest, key, None)
    return ours
