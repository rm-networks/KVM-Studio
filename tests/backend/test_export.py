"""Export to OVA: what the archive holds, and what is refused."""

from __future__ import annotations

import hashlib
import tarfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from lxml import etree

from kvmstudio.backend import Conflict
from kvmstudio.backend.common import appliance, ova, qemu_img
from kvmstudio.backend.common.ova import file_stem
from kvmstudio.backend.types import ExportFormat

from .helpers import AUTH
from .test_clone import pytestmark, source, wait  # noqa: F401

NS = {
    "ovf": "http://schemas.dmtf.org/ovf/envelope/1",
    "rasd": "http://schemas.dmtf.org/wbem/wscim/1/cim-schema/2/CIM_ResourceAllocationSettingData",
}


def export(client: TestClient, uuid: str, folder: Path, name: str = "web 1", **more: str) -> Any:
    body = {"folder": str(folder), "name": name, **more}
    return client.post(f"/api/vms/{uuid}/export", headers=AUTH, json=body)


def test_the_archive_is_complete(
    lib_client: TestClient,
    source: str,  # noqa: F811
    tmp_path: Path,
) -> None:
    out = tmp_path / "out"
    out.mkdir()
    response = export(lib_client, source, out)
    assert response.status_code == 202, response.json()
    done = wait(lib_client, response.json())
    assert done["state"] == "done", done
    # Nothing but the archive is left.
    assert [p.name for p in out.iterdir()] == ["web 1.ova"]

    files = tmp_path / "files"
    with tarfile.open(out / "web 1.ova") as tar:
        assert tar.getnames() == ["src-vm.ovf", "src-vm.mf", "src-vm-disk1.vmdk"]
        tar.extractall(files, filter="data")
    for line in (files / "src-vm.mf").read_text().splitlines():
        name, digest = line.removeprefix("SHA256(").split(")= ")
        assert hashlib.sha256((files / name).read_bytes()).hexdigest() == digest

    info = qemu_img.image_info(files / "src-vm-disk1.vmdk", "vmdk")
    assert info is not None
    assert info["virtual-size"] == 1024**3
    assert info["format-specific"]["data"]["create-type"] == "streamOptimized"

    root = etree.fromstring((files / "src-vm.ovf").read_bytes())
    file = root.find("ovf:References/ovf:File", NS)
    assert file is not None
    assert file.get(f"{{{NS['ovf']}}}size") == str((files / "src-vm-disk1.vmdk").stat().st_size)
    kinds = [e.text for e in root.iterfind(".//rasd:ResourceType", NS)]
    # Processors, memory, SATA controller, disk, two network cards.
    assert kinds == ["3", "4", "20", "17", "10", "10"]
    amounts = [e.text for e in root.iterfind(".//rasd:VirtualQuantity", NS)]
    assert amounts == ["1", "512"]


def test_a_folder_that_other_software_opens(
    lib_client: TestClient,
    source: str,  # noqa: F811
    tmp_path: Path,
) -> None:
    done = wait(lib_client, export(lib_client, source, tmp_path, "web", format="ovf").json())
    assert done["state"] == "done", done
    folder = tmp_path / "web"
    names = sorted(p.name for p in folder.iterdir())
    assert names == ["src-vm-disk1.vmdk", "src-vm.mf", "src-vm.ovf"]
    for line in (folder / "src-vm.mf").read_text().splitlines():
        name, digest = line.removeprefix("SHA256(").split(")= ")
        assert hashlib.sha256((folder / name).read_bytes()).hexdigest() == digest
    assert appliance.read(folder / "src-vm.ovf").name == "src-vm"
    again = export(lib_client, source, tmp_path, "web", format="ovf")
    assert again.json()["error"]["code"] == "export.exists"


@pytest.mark.parametrize(
    ("fmt", "known"),
    [("qcow2", "qcow2"), ("vmdk", "vmdk"), ("vdi", "vdi"), ("vhdx", "vhdx"), ("raw", "raw")],
)
def test_the_disks_alone(
    lib_client: TestClient,
    source: str,  # noqa: F811
    tmp_path: Path,
    fmt: str,
    known: str,
) -> None:
    done = wait(lib_client, export(lib_client, source, tmp_path, "web", format=fmt).json())
    assert done["state"] == "done", done
    info = qemu_img.image_info(tmp_path / f"web.{fmt}", known)
    assert info is not None
    assert info["virtual-size"] == 1024**3
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".")]


def test_each_disk_has_its_file(tmp_path: Path) -> None:
    def names(fmt: ExportFormat) -> list[str]:
        return [p.name for p in ova.targets(tmp_path / f"web.{fmt}", fmt, 3)]

    assert names("vdi") == ["web.vdi", "web-2.vdi", "web-3.vdi"]
    assert names("ova") == ["web.ova"]
    (tmp_path / "web-2.vdi").touch()
    disks = [ova.Source(tmp_path / "d", "qcow2", 1)] * 3
    with pytest.raises(Conflict):
        ova.check_free(tmp_path / "web.vdi", "vdi", disks)
    with pytest.raises(Conflict):
        ova.check_free(tmp_path / "a.vdi", "vdi", [])


def test_what_is_refused(
    lib_client: TestClient,
    source: str,  # noqa: F811
    tmp_path: Path,
) -> None:
    (tmp_path / "web 1.ova").write_bytes(b"mine")
    assert export(lib_client, source, tmp_path).json()["error"]["code"] == "export.exists"
    assert (tmp_path / "web 1.ova").read_bytes() == b"mine"
    assert export(lib_client, source, tmp_path, "../x").status_code == 422
    assert export(lib_client, source, tmp_path / "none").status_code == 404
    iso = export(lib_client, source, tmp_path / "iso")
    assert iso.json()["error"]["code"] == "export.iso_library"
    lib_client.post(f"/api/vms/{source}/power/start", headers=AUTH)
    assert export(lib_client, source, tmp_path, "b").json()["error"]["code"] == "vm.not_shut_off"


def test_file_names_every_system_accepts() -> None:
    assert file_stem("Firewall - BSD") == "Firewall-BSD"
    assert file_stem("éàü") == "vm"
