"""PCI devices given to a VM and folders shared with it."""

from __future__ import annotations

import os
import pwd
import subprocess
from pathlib import Path
from typing import Any

import pytest
from lxml import etree

from kvmstudio.backend import Conflict, Denied, Invalid, NotFound, Unsupported
from kvmstudio.backend.common import folder_rules
from kvmstudio.backend.linux import folders, pci
from kvmstudio.config import Config, IsoLibrary

WRAPPER = Path(__file__).parents[2] / "packaging/bin/kvm-studio-virtiofsd"
# The CI runs as root, whose folders are never shared: these are of another account.
PERSON = os.getuid() or 1
NVIDIA, SOUND = "0000:01:00.0", "0000:01:00.1"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text + "\n")


def _pci(sys: Path, group: int, address: str, code: str) -> Path:
    device = sys / "devices" / "pci0000:00" / address
    _write(device / "class", f"0x{code}00")
    folder = sys / "kernel" / "iommu_groups" / str(group) / "devices"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / address).symlink_to(device)
    return device


@pytest.fixture
def host(tmp_path: Path) -> tuple[Path, Path, Path]:
    sys = tmp_path / "sys"
    _pci(sys, 0, "0000:00:00.0", "0600")
    screen = _pci(sys, 1, "0000:00:02.0", "0300")
    _write(screen / "boot_vga", "1")
    _pci(sys, 2, "0000:00:01.0", "0604")
    _pci(sys, 2, NVIDIA, "0300")
    _pci(sys, 2, SOUND, "0403")
    _write(_pci(sys, 3, "0000:02:00.0", "0200") / "net" / "enp2s0" / "operstate", "up")
    _write(_pci(sys, 4, "0000:03:00.0", "0200") / "net" / "enp3s0" / "operstate", "down")
    disk = _pci(sys, 5, "0000:04:00.0", "0108") / "nvme" / "nvme0" / "nvme0n1"
    _write(disk / "dev", "259:0")
    _write(disk / "nvme0n1p1" / "partition", "1")
    _write(disk / "nvme0n1p1" / "dev", "259:1")
    _pci(sys, 6, "0000:00:1f.0", "0601")
    _pci(sys, 6, "0000:00:1f.2", "0106")
    _pci(sys, 6, "0000:00:1f.3", "0c05")
    keyboard = _pci(sys, 7, "0000:00:14.0", "0c03") / "usb1" / "1-2" / "1-2:1.0"
    _write(keyboard / "bInterfaceClass", "03")
    _pci(sys, 8, "0000:00:15.0", "0c03")
    blocks = sys / "class" / "block"
    blocks.mkdir(parents=True)
    (blocks / "nvme0n1").symlink_to(disk)
    (blocks / "nvme0n1p1").symlink_to(disk / "nvme0n1p1")
    mountinfo, swaps = tmp_path / "mountinfo", tmp_path / "swaps"
    mountinfo.write_text("36 1 259:1 / / rw - ext4 /dev/nvme0n1p1 rw\n")
    swaps.write_text("Filename Type Size Used Priority\n")
    return sys, mountinfo, swaps


def test_the_groups_of_the_host(host: tuple[Path, Path, Path]) -> None:
    found = {g.id: g for g in pci.host_groups({NVIDIA: "NVIDIA RTX"}, *host)}
    assert set(found) == {1, 2, 3, 4, 5, 6, 7, 8}  # group 0 is only the computer itself
    # The bridge above a card stays with the host.
    assert [(d.address, d.name, d.kind) for d in found[2].devices] == [
        (NVIDIA, "NVIDIA RTX", "graphics"),
        (SOUND, SOUND, "audio"),
    ]
    assert {n: g.in_use for n, g in found.items()} == {
        1: ["screen"],
        2: [],
        3: ["enp2s0"],
        4: [],
        5: ["nvme0n1p1"],
        6: ["system"],
        7: ["input"],  # the keyboard would leave with it
        8: [],
    }


@pytest.fixture
def vm(conn: Any) -> Any:
    xml = (
        "<domain type='test'><name>guest</name><memory unit='MiB'>64</memory>"
        "<os><type>hvm</type></os><devices/></domain>"
    )
    dom = conn.run(lambda c: c.defineXML(xml))
    yield dom
    if dom.isActive():
        dom.destroy()
    dom.undefine()


def _devices(dom: Any) -> etree._Element:
    return etree.fromstring(dom.XMLDesc(0).encode())


@pytest.fixture
def groups(conn: Any, host: tuple[Path, Path, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    real = pci.host_groups
    monkeypatch.setattr(pci, "_names", lambda _c: {})
    monkeypatch.setattr(pci, "host_groups", lambda names: real(names, *host))


@pytest.mark.usefixtures("groups")
def test_a_group_is_given_and_taken_back_whole(conn: Any, vm: Any) -> None:
    uuid = vm.UUIDString()
    pci.add(conn, uuid, 2)
    given = _devices(vm).findall("devices/hostdev[@type='pci']")
    assert [h.get("managed") for h in given] == ["yes", "yes"]
    assert [d.address for d in pci.of_vm(conn, uuid)] == [NVIDIA, SOUND]
    assert next(g for g in pci.groups(conn) if g.id == 2).vms == [(uuid, "guest")]
    pci.add(conn, uuid, 2)  # already there: nothing twice
    assert len(pci.of_vm(conn, uuid)) == 2
    pci.remove(conn, uuid, SOUND)
    assert pci.of_vm(conn, uuid) == []
    with pytest.raises(NotFound):
        pci.remove(conn, uuid, SOUND)


@pytest.mark.usefixtures("groups")
def test_what_the_host_uses_stays_with_it(conn: Any, vm: Any) -> None:
    for group in (1, 3, 5, 6):
        with pytest.raises(Conflict) as refused:
            pci.add(conn, vm.UUIDString(), group)
        assert refused.value.code == "pci.in_use"
    with pytest.raises(NotFound):
        pci.add(conn, vm.UUIDString(), 99)
    vm.create()
    with pytest.raises(Conflict):
        pci.add(conn, vm.UUIDString(), 2)


def _give(folder: Path) -> None:
    if os.getuid() == 0:
        for path in [folder, *folder.rglob("*")]:
            os.chown(path, PERSON, -1)


@pytest.fixture
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Config:
    home = tmp_path / "home"
    for name in ("work", "KVM-Studio/VM/web", "iso"):
        (home / name).mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: home)
    config = Config()
    config.storage.vm_default_location = home  # the library is in KVM-Studio, there
    config.iso_libraries = [IsoLibrary(name="ISO", path=home / "iso")]
    _give(home)
    monkeypatch.setattr(os, "getuid", lambda: PERSON)
    return config


def test_which_folders_can_be_shared(config: Config, tmp_path: Path) -> None:
    home = tmp_path / "home"
    assert folder_rules.check_folder(config, str(home / "work")) == (home / "work", False)
    # ISO libraries are only read, whoever asks.
    assert folder_rules.check_folder(config, str(home / "iso")) == (home / "iso", True)
    (home / "work" / "way").symlink_to(home / "KVM-Studio")
    for path, error in (
        (str(home), Denied),
        (str(tmp_path), Denied),
        ("/etc", Denied),
        (str(home / "KVM-Studio"), Denied),
        (str(home / "KVM-Studio" / "VM" / "web"), Denied),
        (str(home / "work" / "way"), Denied),
        (str(home / "none"), NotFound),
        ("work", Invalid),
    ):
        with pytest.raises(error):
            folder_rules.check_folder(config, path)


def test_a_folder_is_shared_then_not(
    conn: Any, vm: Any, config: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(folders, "check_program", lambda: None)
    uuid, work = vm.UUIDString(), str(tmp_path / "home" / "work")
    added = folders.add(conn, config, uuid, "work", work, read_only=False)
    assert folders.all_folders(conn, uuid) == [added]
    assert (added.path, added.read_only, added.as_root) == (work, False, False)
    root = _devices(vm)
    assert root.find("memoryBacking/access").get("mode") == "shared"  # type: ignore[union-attr]
    assert root.find("devices/filesystem/binary").get("path") == str(folders.PROGRAM)  # type: ignore[union-attr]
    with pytest.raises(Conflict):
        folders.add(conn, config, uuid, "work", work, read_only=False)
    with pytest.raises(Invalid):
        folders.add(conn, config, uuid, "a b", work, read_only=False)
    folders.add(conn, config, uuid, "iso", str(tmp_path / "home" / "iso"), read_only=False)
    assert folders.all_folders(conn, uuid)[1].read_only
    folders.remove(conn, uuid, "work")
    assert _devices(vm).find("memoryBacking") is not None
    folders.remove(conn, uuid, "iso")
    assert _devices(vm).find("memoryBacking") is None
    with pytest.raises(NotFound):
        folders.remove(conn, uuid, "iso")


def test_the_program_must_be_recent_enough(tmp_path: Path) -> None:
    program = tmp_path / "virtiofsd"
    with pytest.raises(Unsupported):
        folders.check_program(program)
    for version, fine in (("1.13.2", True), ("2.0.0", True), ("1.10.0", False)):
        program.write_text(f"#!/bin/sh\necho virtiofsd {version}\n")
        program.chmod(0o755)
        if fine:
            folders.check_program(program)
        else:
            with pytest.raises(Unsupported):
                folders.check_program(program)


def _wrapper(tmp_path: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    """The program of the package, with what it would start replaced by an echo."""
    tools = tmp_path / "tools"
    tools.mkdir(exist_ok=True)
    for name in ("virtiofsd", "setpriv"):
        (tools / name).write_text(f'#!/bin/sh\necho {name} "$@"\n')
        (tools / name).chmod(0o755)
    text = WRAPPER.read_text()
    text = text.replace("PATH=/usr/sbin", f"PATH={tools}:/usr/sbin")
    text = text.replace("in /usr/libexec/virtiofsd", f"in {tools}/virtiofsd")
    return subprocess.run(["/bin/sh", "-c", text, "sh", *arguments], capture_output=True, text=True)  # noqa: S603


def test_root_is_given_up_for_the_owner_of_the_folder(tmp_path: Path) -> None:
    folder = tmp_path / "with space"
    folder.mkdir()
    _give(folder)
    group = pwd.getpwuid(PERSON).pw_gid
    for arguments in (["--shared-dir", str(folder)], [f"--shared-dir={folder}"]):
        said = _wrapper(tmp_path, "--fd=3", *arguments).stdout
        assert said.startswith(f"setpriv --reuid={PERSON} --regid={group} ")
        assert "--bounding-set=-all --no-new-privs" in said
        assert str(folder) in said
    assert "setpriv" not in _wrapper(tmp_path, "--print-capabilities").stdout


@pytest.mark.parametrize("arguments", [["--shared-dir", "/etc"], ["--shared-dir", "/none"], []])
def test_nothing_starts_as_root(tmp_path: Path, arguments: list[str]) -> None:
    done = _wrapper(tmp_path, *arguments)
    assert done.returncode != 0
    assert "setpriv" not in done.stdout
