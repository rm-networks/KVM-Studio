"""Updating KVM Studio on Windows: its setup, checked before it starts."""

from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ...services.updates import TIMEOUT_S, asset_of, fetch, trusted
from ..errors import Failed, Unavailable

if TYPE_CHECKING:
    from ...services.tasks import Task

BLOCK = 1024 * 1024
# Its progress is shown, nothing is asked. /reopen is ours (kvm-studio.iss).
SILENT = "/SILENT /NORESTART /reopen=1"


def expected_sum(sums: str, name: str) -> str:
    """Of a file, in the SHA256SUMS of its release."""
    for line in sums.splitlines():
        digest, _, file = line.partition(" ")
        if file.strip(" *") == name and len(digest) == 64:
            return digest.lower()
    raise Failed("update.damaged", f"{name} is not in SHA256SUMS")


def save(url: str, path: Path, wanted: str, task: Task) -> None:
    """Download a file, kept only when it has this SHA-256."""
    digest = hashlib.sha256()
    try:
        request = urllib.request.Request(  # noqa: S310
            url, headers={"User-Agent": "kvm-studio"}
        )
        with (
            urllib.request.urlopen(request, timeout=TIMEOUT_S, context=trusted()) as answer,  # noqa: S310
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
    except OSError as exc:
        path.unlink(missing_ok=True)
        raise Unavailable("update.unreachable", str(exc)) from exc
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    if digest.hexdigest() != wanted:
        path.unlink(missing_ok=True)
        raise Failed("update.damaged", path.name)


def download(version: str, folder: Path, task: Task) -> Path:
    name = f"kvm-studio-{version}-x64-setup.exe"
    try:
        wanted = expected_sum(fetch(asset_of(version, "SHA256SUMS")).decode(), name)
    except (OSError, UnicodeDecodeError) as exc:
        raise Unavailable("update.unreachable", str(exc)) from exc
    save(asset_of(version, name), folder / name, wanted, task)
    return folder / name


def update(version: str, task: Task) -> dict[str, Any]:
    """The setup asks for the rights, closes KVM Studio, then opens the new one."""
    folder = Path(tempfile.mkdtemp(prefix="kvm-studio-"))
    setup = download(version, folder, task)
    if sys.platform == "win32":
        os.startfile(setup, "open", SILENT)  # noqa: S606 (just downloaded and checked)
    return {"setup": True}
