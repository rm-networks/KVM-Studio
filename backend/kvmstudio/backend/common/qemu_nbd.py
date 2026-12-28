"""Serves an image of this computer on a private socket (NBD), to read or write parts of it."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from ..errors import Failed
from .qemu_img import _with_us

_READY_S = 20.0


@contextmanager
def served(path: Path, fmt: str, *, snapshot: str = "", write: bool = False) -> Iterator[Path]:
    """The socket. Read only, a disk that a VM is using can be served too: what it is
    writing may be missed."""
    program = shutil.which("qemu-nbd")
    if program is None:
        raise Failed("storage.failed", "qemu-nbd is not installed")
    folder = Path(tempfile.mkdtemp(prefix="kvmstudio-"))  # 0700
    socket = folder / "nbd"
    command = [program, "--persistent", f"--socket={socket}"]
    if write:
        command += ["--discard=unmap", "--detect-zeroes=unmap"]
    else:
        command.append("--read-only")
    # Shared: the VM that uses it does not have to let go of it.
    name = str(path).replace(",", ",,")
    image = f"driver={fmt},file.filename={name}{'' if write else ',force-share=on'}"
    if snapshot:
        command.append(f"--load-snapshot=snapshot.name={snapshot}")
    proc = subprocess.Popen(  # noqa: S603
        [*_with_us(), *command, "--image-opts", image],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        end = time.monotonic() + _READY_S
        while not socket.exists():
            if proc.poll() is not None or time.monotonic() > end:
                proc.kill()
                said = proc.stderr.read().decode(errors="replace") if proc.stderr else ""
                raise Failed("storage.failed", said.strip() or f"{path.name} cannot be read")
            time.sleep(0.02)
        yield socket
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=60)  # it writes down what it holds
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        if proc.stderr is not None:
            proc.stderr.close()
        shutil.rmtree(folder, ignore_errors=True)
