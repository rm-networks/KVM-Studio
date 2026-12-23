"""What Windows does without openssl and xorriso, checked with the real programs."""

from __future__ import annotations

import shutil
import ssl
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("cryptography", minversion="42")
pytest.importorskip("pycdlib")

from kvmstudio import tls, tls_windows
from kvmstudio.backend.common import cd_image
from kvmstudio.backend.errors import Failed

ADDRESSES = ["192.168.1.20", "10.0.0.5"]


@pytest.mark.skipif(shutil.which("openssl") is None, reason="needs openssl")
def test_openssl_reads_our_certificate(tmp_path: Path) -> None:
    cert, key = tls.paths(tmp_path)
    tls_windows.make("workshop", ADDRESSES, cert, key)
    ours = tls_windows.describe(cert)
    assert ours is not None
    assert ours == tls.describe(cert)
    assert ours[2] == tls.wanted_names(ADDRESSES)
    assert not tls.needs_renewal(cert, ADDRESSES)
    if sys.platform != "win32":  # where the folder decides
        assert key.stat().st_mode & 0o777 == 0o600
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)


def test_a_damaged_certificate_is_made_again(tmp_path: Path) -> None:
    (tmp_path / "cert.pem").write_text("no")
    assert tls_windows.describe(tmp_path / "cert.pem") is None
    assert tls_windows.describe(tmp_path / "missing.pem") is None


@pytest.mark.skipif(shutil.which("xorriso") is None, reason="needs xorriso")
def test_xorriso_reads_our_cd(tmp_path: Path) -> None:
    content = tmp_path / "content"
    content.mkdir()
    (content / "install.sh").write_text("#!/bin/sh\n")
    (content / "virtio-win-guest-tools.exe").write_bytes(b"MZ" + bytes(100_000))
    cd = tmp_path / "tools.iso"
    cd_image.write_cd(content, "KS_TOOLS", cd)
    said = subprocess.run(  # noqa: S603
        ["xorriso", "-indev", str(cd), "-lsl", "/"],  # noqa: S607
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    assert "KS_TOOLS" in said.stderr
    assert "-r-xr-xr-x" in next(x for x in said.stdout.splitlines() if "install.sh" in x)
    out = tmp_path / "out.exe"
    cd_image.extract(cd, "virtio-win-guest-tools.exe", out)
    assert out.read_bytes() == (content / "virtio-win-guest-tools.exe").read_bytes()
    with pytest.raises(Failed):
        cd_image.extract(cd, "missing.exe", tmp_path / "missing.exe")
    assert not (tmp_path / "missing.exe").exists()
