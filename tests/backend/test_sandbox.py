"""The computer seen from the sandbox of the Flatpak."""

import os
from pathlib import Path

import pytest

from kvmstudio.backend.linux import iso_access, sandbox, setup
from kvmstudio.backend.linux.host_kvm import kvm_state

QEMU = iso_access.Identity(107, 107, frozenset({107}), None)


def test_the_group_is_read_on_the_computer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "group").write_text("wheel:x:10:tom\nlibvirt:x:979:tom,ann\nempty:x:5:\n")
    assert sandbox.host_group("libvirt", tmp_path) == ["tom", "ann"]
    assert sandbox.host_group("empty", tmp_path) == []
    assert sandbox.host_group("kvm", tmp_path) is None
    assert sandbox.host_group("libvirt", tmp_path / "none") is None
    monkeypatch.setattr(setup, "in_flatpak", lambda: True)
    monkeypatch.setattr(setup, "host_group", lambda _name: ["somebody-else"])
    assert setup.libvirt_group_state("qemu:///system") == "not_member"


def test_a_closed_folder_is_told_from_one_opened_to_somebody(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(iso_access, "in_flatpak", lambda: True)
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    assert home.stat().st_uid == os.getuid()
    assert not iso_access.allowed(home, QEMU, iso_access.X)
    entry = (iso_access.ACL_USER, 1, sandbox.NO_ID)
    monkeypatch.setattr(iso_access, "_acl_entries", lambda _path: [entry])
    assert iso_access.allowed(home, QEMU, iso_access.X)


def test_kvm_without_sys_module(tmp_path: Path) -> None:
    (tmp_path / "proc").mkdir()
    (tmp_path / "proc" / "cpuinfo").write_text("flags : fpu svm\n")
    (tmp_path / "dev").mkdir()
    (tmp_path / "dev" / "kvm").touch()
    state = kvm_state(tmp_path, "7.0")
    assert (state.module, state.problem, state.nested) == ("kvm_amd", None, None)
