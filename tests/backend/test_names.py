from __future__ import annotations

from pathlib import Path

import pytest

from kvmstudio.names import is_file_name
from kvmstudio.paths import _on_another_computer
from kvmstudio.private_files import write_private


@pytest.mark.parametrize("name", ["debian 13", "a", "Büro", "console", "com10", "x" * 64])
def test_names_good_everywhere(name: str) -> None:
    assert is_file_name(name, windows=False)
    assert is_file_name(name, windows=True)


@pytest.mark.parametrize(
    "name", ["C:", "a:b", "a?", 'a"b', "<a>", "a|b", "a*", "CON", "nul", "Aux.txt", "lpt1", "end."]
)
def test_names_windows_would_turn_into_something_else(name: str) -> None:
    assert is_file_name(name, windows=False)
    assert not is_file_name(name, windows=True)


@pytest.mark.parametrize("name", ["", ".hidden", " a", "a ", "a/b", "a\\b", "..", "a\n", "x" * 65])
def test_names_refused_everywhere(name: str) -> None:
    assert not is_file_name(name, windows=False)
    assert not is_file_name(name, windows=True)


@pytest.mark.parametrize(
    ("path", "elsewhere"),
    [
        (r"C:\VMs\a.qcow2", False),
        (r"\\nas\vms\a.qcow2", True),
        ("//nas/vms/a.qcow2", True),
        (r"\\?\UNC\nas\vms\a", True),
        (r"\\.\PhysicalDrive0", True),
    ],
)
def test_a_path_of_another_computer_is_known_without_opening_it(path: str, elsewhere: bool) -> None:
    assert _on_another_computer(path, Path("/library")) is elsewhere


def test_private_files_replace_and_do_not_follow_links(tmp_path: Path) -> None:
    target = tmp_path / "secrets" / "guest.hash"
    write_private(target, b"one")
    write_private(target, b"two")
    assert target.read_bytes() == b"two"
    assert target.stat().st_mode & 0o777 == 0o600
    victim = tmp_path / "victim"
    victim.write_text("kept")
    target.with_suffix(".tmp").symlink_to(victim)
    with pytest.raises(OSError, match=r"guest\.tmp"):
        write_private(target, b"three")
    assert victim.read_text() == "kept"
