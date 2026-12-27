"""The tools CD in the drive of a VM of a Proxmox VE server."""

from __future__ import annotations

from pathlib import Path

import pytest

from kvmstudio.backend.common import tools_cd

from .answers import code
from .fake_pve import FakePve
from .test_pve import Studio, certificate, pve, studio  # noqa: F401 (fixtures)


@pytest.fixture(autouse=True)
def small_cd(monkeypatch: pytest.MonkeyPatch) -> None:
    def build(_family: str, dest: Path, _virtio: Path | None = None) -> Path:
        dest.write_bytes(b"cd")
        return dest

    monkeypatch.setattr(tools_cd, "build_iso", build)


def test_the_cd_is_sent_once_and_replaces_nothing(studio: Studio, pve: FakePve) -> None:  # noqa: F811
    pve.add(100, status="running")
    pve.vms[100].update(
        ostype="l26", ide0="local:iso/debian.iso,media=cdrom", ide2="none,media=cdrom"
    )
    url = f"{studio.connect()}/vms/100/guest-tools"
    found = studio.http.get(url).json()
    assert (found["active"], found["family"], found["inserted"]) == (True, "linux", False)

    done = studio.http.post(url, json={"family": "linux"}).json()
    # The agent was off: the VM only has its channel at its next start.
    assert (done["drive"], done["restart_required"]) == ("ide2", True)
    assert pve.vms[100]["ide0"] == "local:iso/debian.iso,media=cdrom"
    (volume,) = pve.uploads
    assert volume.startswith("local:iso/kvmstudio-tools-linux-")
    assert pve.vms[100]["ide2"] == f"{volume},media=cdrom"
    assert int(pve.vms[100]["agent"]) == 1
    assert studio.http.get(url).json()["inserted"]

    done = studio.http.post(url, json={"family": "linux"}).json()
    assert (done["drive"], done["restart_required"]) == ("ide2", False)
    assert len(pve.called("POST", ".*/upload")) <= 1
    assert studio.http.post(f"{url}/eject").json() == {"drives": ["ide2"]}
    assert pve.vms[100]["ide2"] == "none,media=cdrom"


def test_windows_needs_the_virtio_image(studio: Studio, pve: FakePve) -> None:  # noqa: F811
    pve.add(100, status="running")
    pve.vms[100].update(ostype="win11")
    url = f"{studio.connect()}/vms/100/guest-tools"
    assert studio.http.get(url).json()["family"] == "windows"
    assert code(studio.http.post(url, json={"family": "windows"})) == "guest.no_virtio_iso"
    assert not pve.uploads
