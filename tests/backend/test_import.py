"""Import of appliances and disks made elsewhere (F-85), with real images."""

from __future__ import annotations

import hashlib
import io
import os
import struct
import subprocess
import tarfile
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from kvmstudio.app import create_app
from kvmstudio.backend.common import appliance, foreign, ova, ovf, qemu_img
from kvmstudio.backend.errors import BackendError
from kvmstudio.backend.linux import tpm
from kvmstudio.backend.linux.connection import LibvirtConnection
from kvmstudio.backend.types import Kept, StateKind
from kvmstudio.config import Config
from kvmstudio.services.tasks import Task

from .conftest import TOKEN

CONTENT = b"what the guest wrote" * 100
VBOX = """<?xml version="1.0"?>
<Envelope ovf:version="1.0" xmlns="http://schemas.dmtf.org/ovf/envelope/1"
  xmlns:ovf="http://schemas.dmtf.org/ovf/envelope/1"
  xmlns:rasd="http://schemas.dmtf.org/wbem/wscim/1/cim-schema/2/CIM_ResourceAllocationSettingData"
  xmlns:vbox="http://www.virtualbox.org/ovf/machine">
  <References><File ovf:href="{file}" ovf:id="file1"/></References>
  <DiskSection><Info/><Disk ovf:capacity="4194304" ovf:diskId="vmdisk1" ovf:fileRef="file1"/>
  </DiskSection>
  <VirtualSystem ovf:id="web 01"><Info/>
    <OperatingSystemSection ovf:id="96"><Info/><Description>Debian_64</Description>
    </OperatingSystemSection>
    <VirtualHardwareSection><Info/>
      <Item><rasd:ResourceType>3</rasd:ResourceType><rasd:VirtualQuantity>4</rasd:VirtualQuantity></Item>
      <Item><rasd:AllocationUnits>MegaBytes</rasd:AllocationUnits>
        <rasd:ResourceType>4</rasd:ResourceType><rasd:VirtualQuantity>3072</rasd:VirtualQuantity></Item>
      <Item><rasd:ElementName>sound</rasd:ElementName><rasd:ResourceType>35</rasd:ResourceType></Item>
      <Item><rasd:HostResource>/disk/vmdisk1</rasd:HostResource>
        <rasd:ResourceType>17</rasd:ResourceType></Item>
      <Item><rasd:Connection>NAT</rasd:Connection><rasd:ResourceSubType>PCNet32</rasd:ResourceSubType>
        <rasd:ResourceType>10</rasd:ResourceType></Item>
    </VirtualHardwareSection>
    <vbox:Machine><Hardware><Firmware type="EFI"/></Hardware></vbox:Machine>
  </VirtualSystem>
</Envelope>"""


def image(folder: Path, name: str, fmt: str, *options: str) -> Path:
    raw = folder / "source.raw"
    raw.write_bytes(CONTENT.ljust(4 * 1024 * 1024, b"\0"))
    made = folder / name
    args = ["convert", "-f", "raw", "-O", fmt, *options, str(raw), str(made)]
    subprocess.run(["qemu-img", *args], check=True)  # noqa: S603, S607
    raw.unlink()
    return made


def content(path: Path) -> bytes:
    raw = path.with_suffix(".check")
    qemu_img.convert(path, "qcow2", raw, "raw")
    return raw.read_bytes()[: len(CONTENT)]


def digest(path: Path) -> str:
    """Of the whole disk, as the VM sees it."""
    raw = path.with_suffix(".check")
    qemu_img.convert(path, "qcow2", raw, "raw")
    return hashlib.sha256(raw.read_bytes()).hexdigest()


def archive(folder: Path, files: dict[str, bytes]) -> Path:
    path = folder / "vm.ova"
    with tarfile.open(path, "w") as tar:
        for name, data in files.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            tar.addfile(entry, io.BytesIO(data))
    return path


def refused(path: Path) -> str:
    with pytest.raises(BackendError) as caught:
        appliance.read(path)
    return caught.value.code


@pytest.mark.parametrize(
    ("name", "fmt", "options"),
    [
        ("a.vmdk", "vmdk", ()),
        ("a.vmdk", "vmdk", ("-o", "subformat=streamOptimized")),
        ("a.vmdk", "vmdk", ("-o", "subformat=twoGbMaxExtentSparse")),
        ("a.vdi", "vdi", ()),
        ("a.vhd", "vpc", ()),
        ("a.vhd", "vpc", ("-o", "subformat=fixed")),
        ("a.vhdx", "vhdx", ()),
        ("a.qcow2", "qcow2", ()),
        ("a.img", "raw", ()),
    ],
)
def test_a_lone_disk(tmp_path: Path, name: str, fmt: str, options: tuple[str, ...]) -> None:
    found = appliance.read(image(tmp_path, name, fmt, *options))
    (disk,) = found.disks
    assert disk.capacity >= 4 * 1024 * 1024
    assert (found.name, found.uefi, found.warnings) == ("a", False, ["disk_only"])
    foreign.convert(disk, tmp_path / "out.qcow2", lambda _p: None)
    assert content(tmp_path / "out.qcow2") == CONTENT


def test_a_disk_is_read_inside_its_archive(tmp_path: Path) -> None:
    disk = image(tmp_path, "d.vmdk", "vmdk", "-o", "subformat=streamOptimized").read_bytes()
    text = VBOX.format(file="d.vmdk").encode()
    sums = "".join(
        f"SHA256({n})= {hashlib.sha256(d).hexdigest()}\n"
        for n, d in (("v.ovf", text), ("d.vmdk", disk))
    )
    path = archive(tmp_path, {"v.ovf": text, "v.mf": sums.encode(), "d.vmdk": disk})
    found = appliance.read(path)
    assert (found.name, found.vcpus, found.memory_mib) == ("web 01", 4, 3072)
    assert (found.profile, found.uefi) == ("linux", True)
    assert [(n.network, n.model) for n in found.nics] == [("NAT", "e1000e")]
    assert (found.ignored, found.warnings) == (["sound"], [])
    foreign.convert(found.disks[0], tmp_path / "out.qcow2", lambda _p: None)
    assert content(tmp_path / "out.qcow2") == CONTENT

    # One byte changed on the way is found.
    appliance.verify(found.disks[0], found.sums["d.vmdk"], lambda _n: None)
    data = bytearray(path.read_bytes())
    data[(found.disks[0].offset or 0) + found.disks[0].size // 2] ^= 1
    path.write_bytes(data)
    with pytest.raises(BackendError) as caught:
        appliance.verify(found.disks[0], found.sums["d.vmdk"], lambda _n: None)
    assert caught.value.code == "import.damaged"


def test_a_disk_that_reads_other_files_is_refused(tmp_path: Path) -> None:
    secret = tmp_path / "home" / "secret.raw"
    secret.parent.mkdir()
    secret.write_bytes(b"s" * 4 * 1024 * 1024)
    evil = tmp_path / "evil.vmdk"
    text = (
        "# Disk DescriptorFile\nversion=1\nCID=1\nparentCID={cid}\n"
        'createType="monolithicFlat"\nRW 8192 FLAT "{file}" 0\n'
    )
    for file in (str(secret), "home/secret.raw", "../x"):
        evil.write_text(text.format(cid="ffffffff", file=file))
        assert refused(evil) == "import.unsafe_disk"
    (tmp_path / "link.raw").symlink_to(secret)
    evil.write_text(text.format(cid="ffffffff", file="link.raw"))
    assert refused(evil) == "import.unsafe_disk"
    evil.write_text(text.format(cid="12345678", file="flat.raw"))
    assert refused(evil) == "import.unsafe_disk"
    # In an archive there is nothing beside it.
    descriptor = text.format(cid="ffffffff", file="flat.raw").encode()
    ova = archive(tmp_path, {"v.ovf": VBOX.format(file="d.vmdk").encode(), "d.vmdk": descriptor})
    assert refused(ova) == "import.unsafe_disk"

    overlay = tmp_path / "overlay.qcow2"
    qemu_img.create_overlay(overlay, secret, "raw")
    assert refused(overlay) == "import.unsafe_disk"
    data = tmp_path / "data.qcow2"
    subprocess.run(  # noqa: S603
        ["qemu-img", "create", "-q", "-f", "qcow2", "-o", f"data_file={secret}", str(data), "4M"],  # noqa: S607
        check=True,
    )
    assert refused(data) == "import.unsafe_disk"
    assert secret.read_bytes() is not None


def test_what_is_not_an_appliance_is_refused(tmp_path: Path) -> None:
    (tmp_path / "d.vmdk").write_bytes(b"nothing")
    ovf_file = tmp_path / "v.ovf"
    for text, code in (
        ("<a/>", "import.unreadable"),
        ("not xml", "import.unreadable"),
        ("<!DOCTYPE a [<!ENTITY e SYSTEM 'file:///etc/passwd'>]>" + VBOX[21:], "import.unreadable"),
        (VBOX.format(file="../d.vmdk"), "import.unsupported_disk"),
        (VBOX.format(file="gone.vmdk"), "import.missing_file"),
        (VBOX.format(file="d.vmdk"), "import.unsafe_disk"),
    ):
        ovf_file.write_text(text)
        assert refused(ovf_file) == code, text[:60]
    assert refused(archive(tmp_path, {"a.txt": b""})) == "import.no_descriptor"
    (tmp_path / "vm.ova").write_bytes(b"not a tar")
    assert refused(tmp_path / "vm.ova") == "import.unreadable"
    (tmp_path / "a.txt").write_text("")
    assert refused(tmp_path / "a.txt") == "import.unknown_file"


def test_our_own_export_comes_back(tmp_path: Path) -> None:
    disk = image(tmp_path, "d.vmdk", "vmdk", "-o", "subformat=streamOptimized")
    vm = ovf.OvfVm("Srv", "windows", 2, 4096, True, True, [ovf.OvfDisk("d.vmdk", 1, 4194304)],
                   ["LAN", "DMZ"], "notes")  # fmt: skip
    (tmp_path / "v.ovf").write_bytes(ovf.build(vm))
    found = appliance.read(tmp_path / "v.ovf")
    assert (found.name, found.profile, found.memory_mib) == ("Srv", "windows10", 4096)
    assert (found.uefi, found.secure_boot, found.notes) == (True, True, "notes")
    assert [n.network for n in found.nics] == ["LAN", "DMZ"]
    assert found.warnings == ["no_manifest"]
    assert disk.exists()


def backup(folder: Path, **changes: Any) -> Path:
    """An archive as a backup makes it, with what brings the VM back as it was."""
    disk = image(folder, "d.qcow2", "qcow2")

    def keep(work: Path) -> Kept:
        files: dict[StateKind, Path] = {"firmware": work / "a", "tpm": work / "b"}
        for kind, file in files.items():
            file.write_bytes(kind.encode() * 100)
        values: dict[str, Any] = {
            "profile": "windows11", "disk_bus": "nvme", "tpm": True, "files": files, "threads": 2,
            "nics": [("virtio", "52:54:00:00:00:01"), ("e1000e", "52:54:00:00:00:02")],
        }  # fmt: skip
        return Kept(**{**values, **changes})

    def describe(disks: list[ovf.OvfDisk], kept: Kept | None) -> bytes:
        vm = ovf.OvfVm("Srv", "windows", 2, 4096, True, False, disks, ["LAN", "DMZ"])
        return ovf.build(vm, kept)

    file = folder / "backup.ova"
    ova.write(Task("t", "x"), "Srv", [ova.Source(disk, "qcow2", 4194304)], describe, file,
              keep=keep)  # fmt: skip
    return file


def test_a_backup_says_all_of_its_vm(tmp_path: Path) -> None:
    file = backup(tmp_path)
    assert file.stat().st_mode & 0o077 == 0
    found = appliance.read(file)
    assert (found.profile, found.disk_bus, found.tpm) == ("windows11", "nvme", True)
    assert (found.vcpus, found.threads) == (2, 2)
    assert [(n.model, n.mac) for n in found.nics] == [
        ("virtio", "52:54:00:00:00:01"), ("e1000e", "52:54:00:00:00:02"),
    ]  # fmt: skip
    assert len(found.sums) == 3
    assert found.warnings == []
    out = tmp_path / "out"
    for kind, kept in found.state.items():
        appliance.verify(kept, found.sums[kept.name], lambda _n: None)
        appliance.extract(kept, out)
        assert out.read_bytes() == kind.encode() * 100


def test_a_backup_that_was_changed_brings_nothing_unexpected(tmp_path: Path) -> None:
    strange = {
        "profile": "../x", "disk_bus": "usb", "nics": [("x", "01:00:5e:00:00:01"), ("", "\"")],
        "threads": 512,
    }  # fmt: skip
    found = appliance.read(backup(tmp_path, **strange))
    assert (found.profile, found.disk_bus, found.threads) == ("windows10", None, 1)
    assert [(n.model, n.mac) for n in found.nics] == [("e1000e", ""), ("e1000e", "")]
    kept = Kept("other", "sata", False, [], {})
    vm = ovf.OvfVm("Srv", "linux", 1, 512, True, False, [ovf.OvfDisk("d.qcow2", 1, 1)], [])
    text = ovf.build(vm, kept).decode()
    outside = '<State xmlns="https://github.com/rm-networks/kvm-studio/ns/1.0" kind="tpm" '
    outside += 'fileRef="out"/></kvmstudio:BackupSection>'
    text = text.replace("</kvmstudio:BackupSection>", outside)
    (tmp_path / "secret").write_text("x")
    for href in ("../secret", "/etc/passwd"):
        file = f'<ovf:File ovf:href="{href}" ovf:id="out"/></ovf:References>'
        (tmp_path / "v.ovf").write_text(text.replace("</ovf:References>", file))
        assert refused(tmp_path / "v.ovf") == "import.unsupported_disk"


@pytest.fixture
def http(lib_config: Config, conn: LibvirtConnection) -> TestClient:
    app = create_app(lib_config, conn, TOKEN, mode="web")
    return TestClient(
        app, base_url="http://127.0.0.1", headers={"Authorization": f"Bearer {TOKEN}"}
    )


SMALL = {
    "profile": "linux", "vcpus": 1, "memory_mib": 512, "uefi": False,
    "nics": [{"network": "default", "model": "e1000e"}],
}  # fmt: skip


def finish(http: TestClient, body: dict[str, Any]) -> dict[str, Any]:
    return ended(http, http.post("/api/import", json=body))


def ended(http: TestClient, answer: Any) -> dict[str, Any]:
    assert answer.status_code == 202, answer.text
    for _ in range(600):
        task: dict[str, Any] = http.get(f"/api/tasks/{answer.json()['id']}").json()
        if task["state"] != "running":
            return task
        time.sleep(0.05)
    raise AssertionError("the task did not end")


def test_an_appliance_becomes_a_vm(
    http: TestClient, conn: LibvirtConnection, tmp_path: Path, library: Path
) -> None:
    disk = image(tmp_path, "d.vmdk", "vmdk", "-o", "subformat=streamOptimized").read_bytes()
    path = archive(tmp_path, {"v.ovf": VBOX.format(file="d.vmdk").encode(), "d.vmdk": disk})
    before = path.read_bytes()
    plan = http.post("/api/import/plan", json={"path": str(path)}).json()
    assert plan["disks"] == [{"name": "d.vmdk", "size": len(disk), "capacity": 4194304}]
    body = {
        "path": str(path), "name": "Web", "profile": plan["profile"], "vcpus": plan["vcpus"],
        "memory_mib": plan["memory_mib"], "uefi": False,
        "nics": [{"network": "default", "model": "e1000e"}],
    }  # fmt: skip
    task = finish(http, body)
    assert task["state"] == "done", task
    uuid = task["result"]["uuid"]
    try:
        assert content(library / "Web" / "Web.qcow2") == CONTENT
        hardware = http.get(f"/api/vms/{uuid}/hardware").json()
        assert (hardware["memory_mib"], hardware["vcpus"]) == (3072, 4)
        assert http.post("/api/import", json=body).json()["error"]["code"] == "vm.exists"
    finally:
        conn.run(lambda c: c.lookupByUUIDString(uuid).undefine())
    assert path.read_bytes() == before
    log = http.get("/api/activity").json()
    assert ("vm.import", "Web", None) in [(e["kind"], e["target"], e["error"]) for e in log]


def test_a_backup_comes_back_with_its_addresses(
    http: TestClient, conn: LibvirtConnection, tmp_path: Path
) -> None:
    path = str(backup(tmp_path))
    plan = http.post("/api/import/plan", json={"path": path}).json()
    assert (plan["tpm"], plan["disk_bus"]) == (True, "nvme")
    body = {
        "path": path, "name": "Back", "profile": plan["profile"], "vcpus": 1, "memory_mib": 512,
        "uefi": True, "tpm": True, "disk_bus": "sata",
        "nics": [{**nic, "network": "default"} for nic in plan["nics"]],
    }  # fmt: skip
    task = finish(http, body)
    assert task["state"] == "done", task
    uuid = task["result"]["uuid"]
    try:
        # The test driver keeps neither: it is said, and the VM is there.
        assert task["result"]["warnings"] == ["firmware_not_copied", "tpm_not_copied"]
        nics = http.get(f"/api/vms/{uuid}/hardware").json()["nics"]
        assert [n["mac"] for n in nics] == ["52:54:00:00:00:01", "52:54:00:00:00:02"]
        # The VM is there: a second one takes other addresses.
        again = http.post("/api/import/plan", json={"path": path}).json()
        assert [n["mac"] for n in again["nics"]] == ["", ""]
        clash = http.post("/api/import", json={**body, "name": "Again"})
        assert clash.json()["error"]["code"] == "import.mac_used"
    finally:
        conn.run(lambda c: c.lookupByUUIDString(uuid).undefine())


def tpm_of(format_needed: int, *, encrypted: int = 0) -> bytes:
    """The start of a state, as swtpm 0.10 writes it."""
    there = struct.pack(">HIHIH", 1, 9506, 4, 0xAB364723, format_needed)
    return struct.pack(">BBHHI", 2, 1, 10, encrypted, 9522) + there + bytes(100)


@pytest.mark.parametrize(
    ("state", "here", "expected"),
    [
        (tpm_of(4), 0x000902, True),  # Fedora 45 to Debian 13, seen for real
        (tpm_of(4), 0x000A02, False),
        (tpm_of(3), 0x000902, False),
        (tpm_of(5), 0x000A02, True),
        (tpm_of(5), 0x000B00, False),  # one that came later: it is not guessed
        (tpm_of(4), None, False),
        (tpm_of(4, encrypted=1), 0x000902, False),
        (b"short", 0x000902, False),
    ],
)
def test_a_tpm_made_by_a_newer_system_is_known_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: bytes, here: int | None, expected: bool
) -> None:
    def library(_name: str) -> Any:
        if here is None:
            raise OSError("no such library")
        return SimpleNamespace(TPMLIB_GetVersion=lambda: here)

    monkeypatch.setattr(tpm.ctypes, "CDLL", library)
    file = tmp_path / "state"
    file.write_bytes(state)
    assert tpm.too_new(file) is expected


def test_a_restore_says_beforehand_that_the_tpm_will_be_new(
    http: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = str(backup(tmp_path))
    assert http.post("/api/import/plan", json={"path": path}).json()["warnings"] == []
    monkeypatch.setattr(tpm, "too_new", lambda file: file.read_bytes() == b"tpm" * 100)
    plan = http.post("/api/import/plan", json={"path": path}).json()
    assert plan["warnings"] == ["tpm_too_new"]


@pytest.mark.parametrize("way", ["ova", "ovf", "vmdk", "vdi", "vhdx", "qcow2", "raw", "backup"])
def test_what_a_vm_holds_survives_the_way_out_and_back(
    http: TestClient, conn: LibvirtConnection, tmp_path: Path, library: Path, way: str
) -> None:
    out = tmp_path / "out"
    out.mkdir()
    raw, disk = tmp_path / "d.raw", tmp_path / "d.qcow2"
    raw.write_bytes(os.urandom(5 * 1024 * 1024) + bytes(3 * 1024 * 1024) + os.urandom(1024 * 1024))
    qemu_img.convert(raw, "raw", disk, "qcow2")
    first = finish(http, {**SMALL, "path": str(disk), "name": "First"})
    assert first["state"] == "done", first
    made = [first["result"]["uuid"]]
    try:
        url = f"/api/vms/{made[0]}"
        if way == "backup":
            assert http.put(f"{url}/backups", json={"folder": str(out)}).status_code == 204
            answer = http.post(f"{url}/backups")
        else:
            body = {"folder": str(out), "name": "web", "format": way}
            answer = http.post(f"{url}/export", json=body)
        done = ended(http, answer)
        assert done["state"] == "done", done
        (file,) = out.rglob("*.ova" if way == "backup" else f"*.{way}")
        back = finish(http, {**SMALL, "path": str(file), "name": "Back"})
        assert back["state"] == "done", back
        made.append(back["result"]["uuid"])
        assert digest(library / "Back" / "Back.qcow2") == digest(disk)
    finally:
        for uuid in made:
            conn.run(lambda c, u=uuid: c.lookupByUUIDString(u).undefine())  # type: ignore[misc]


def test_a_failed_import_leaves_nothing(http: TestClient, tmp_path: Path, library: Path) -> None:
    disk = image(tmp_path, "d.vmdk", "vmdk")
    body = {"path": str(disk), "name": "Web", "profile": "linux", "vcpus": 1, "memory_mib": 512,
            "uefi": False, "nics": [{"network": "none such", "model": "virtio"}]}  # fmt: skip
    task = finish(http, body)
    assert (task["state"], task["error_code"]) == ("failed", "libvirt.no_network")
    assert list(library.iterdir()) == []
