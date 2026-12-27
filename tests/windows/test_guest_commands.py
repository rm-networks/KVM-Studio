"""The small commands a copy runs in a Windows guest, run on this Windows."""

from __future__ import annotations

import hashlib
import subprocess
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest

from kvmstudio.errors import ApiException
from kvmstudio.services.guest_files import Guest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


class Here:
    """The guest is this computer."""

    goes_on = True

    def exists(self, path: str) -> bool:
        raise AssertionError(path)

    def read(self, path: str, at: int = 0) -> Iterator[bytes]:
        raise AssertionError(path)

    def write(
        self, path: str, blocks: Iterator[bytes], at: int = 0, size: int | None = None
    ) -> None:
        raise AssertionError(path)

    def run(self, command: Sequence[str]) -> tuple[int, str]:
        done = subprocess.run(list(command), capture_output=True, text=True, check=False)  # noqa: S603
        return done.returncode, done.stdout


def test_what_a_copy_does_there(tmp_path: Path) -> None:
    guest = Guest(Here(), windows=True)
    assert guest.runs
    folder = tmp_path / "l'été $env [1]" / "sous dossier"
    guest.make_folders([str(folder)])
    assert guest.exists(str(folder))
    part, path = folder / "a\u2019b.part", folder / "a\u2019b.txt"
    assert not guest.exists(str(path))
    for data in (b"first", b"second"):
        part.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        assert guest.sha256(str(part)) == digest
        assert guest.finish(str(part), str(path), digest)
        assert (path.read_bytes(), part.exists()) == (data, False)
    part.write_bytes(b"other")
    with pytest.raises(ApiException, match=r"damaged|a.b"):
        guest.finish(str(part), str(path), "0" * 64)
    assert path.read_bytes() == b"second"
    guest.empty(str(part))
    assert part.read_bytes() == b""
    alias = guest.make_alias(str(path))
    assert Path(alias).read_bytes() == b"second"
    guest.remove(alias)
    guest.remove(str(part))
    assert not Path(alias).exists()
    assert not part.exists()


def test_how_a_cut_copy_is_found_again(tmp_path: Path) -> None:
    guest = Guest(Here(), windows=True)
    part = tmp_path / "l'été.part"
    assert guest.size(str(part)) == 0
    data = bytes(range(256)) * 6000  # more than one read
    part.write_bytes(data)
    assert guest.size(str(part)) == len(data)
    for count in (1, 1_100_000, len(data)):
        assert guest.begins_with(str(part), count, hashlib.sha256(data[:count]).hexdigest())
    assert not guest.begins_with(str(part), 5, "0" * 64)
    assert not guest.begins_with(str(part), len(data) + 1, hashlib.sha256(data).hexdigest())
