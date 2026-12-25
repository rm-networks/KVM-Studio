"""Updating KVM Studio on Windows: its setup, checked before it starts."""

from __future__ import annotations

import hashlib
import os
import ssl
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ...services.updates import TIMEOUT_S, asset_of, fetch
from ..errors import Failed, Unavailable

if TYPE_CHECKING:
    from ...services.tasks import Task

BLOCK = 1024 * 1024


def expected_sum(sums: str, name: str) -> str:
    """Of a file, in the SHA256SUMS of its release."""
    for line in sums.splitlines():
        digest, _, file = line.partition(" ")
        if file.strip(" *") == name and len(digest) == 64:
            return digest.lower()
    raise Failed("update.damaged", f"{name} is not in SHA256SUMS")


def download(version: str, folder: Path, task: Task) -> Path:
    name = f"kvm-studio-{version}-x64-setup.exe"
    digest = hashlib.sha256()
    path = folder / name
    try:
        wanted = expected_sum(fetch(asset_of(version, "SHA256SUMS")).decode(), name)
        request = urllib.request.Request(  # noqa: S310
            asset_of(version, name), headers={"User-Agent": "kvm-studio"}
        )
        context = ssl.create_default_context()
        with (
            urllib.request.urlopen(request, timeout=TIMEOUT_S, context=context) as answer,  # noqa: S310
            path.open("wb") as out,
        ):
            total = int(answer.headers.get("Content-Length") or 0) or None
            done = 0
            while block := answer.read(BLOCK):
                digest.update(block)
                out.write(block)
                done += len(block)
                task.measure("receiving", done, total)
                task.report(done / total if total else 0.0)
    except (OSError, UnicodeDecodeError) as exc:
        path.unlink(missing_ok=True)
        raise Unavailable("update.unreachable", str(exc)) from exc
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    if digest.hexdigest() != wanted:
        path.unlink(missing_ok=True)
        raise Failed("update.damaged", name)
    return path


def update(version: str, task: Task) -> dict[str, Any]:
    """The setup asks for the rights and closes KVM Studio itself; the VMs go on."""
    folder = Path(tempfile.mkdtemp(prefix="kvm-studio-"))
    setup = download(version, folder, task)
    if sys.platform == "win32":
        os.startfile(setup)  # noqa: S606 (just downloaded and checked)
    return {"setup": True}
