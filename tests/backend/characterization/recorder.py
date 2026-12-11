"""Records what KVM Studio asks libvirt to change, and compares transcripts.

The characterization tests freeze the behaviour at the two edges that must
not move while the code behind them is reorganised: the HTTP answers, and
every call that changes something in libvirt, with the exact XML it carries.
Reads are not recorded: reading less or differently is allowed.
"""

from __future__ import annotations

import difflib
import functools
import os
import re
import subprocess
import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import libvirt
import pytest

HERE = Path(__file__).parent
REFERENCES = HERE / "ref"
NODE_XML = HERE / "node.xml"

# Set to 1 to write the references again from the code as it is.
WRITE = os.environ.get("KVMSTUDIO_WRITE_REFERENCES") == "1"

_WRITES = re.compile(
    r"^(define|create|undefine|destroy|shutdown|reboot|reset|suspend|resume|attach|detach|"
    r"update|set|snapshotCreate|revert|delete|managedSave|rename|block|send|build|wipe|"
    r"upload|resize|storageVolCreate|networkDefine|networkCreate|storagePoolDefine|"
    r"storagePoolCreate|undefineFlags|abortJob)"
)
_CLASSES = [
    libvirt.virConnect,
    libvirt.virDomain,
    libvirt.virNetwork,
    libvirt.virStoragePool,
    libvirt.virStorageVol,
    libvirt.virDomainSnapshot,
]


class Recorder:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self._lock = threading.Lock()
        self.replacements: list[tuple[str, str]] = []

    def normalize(self, text: str) -> str:
        for old, new in self.replacements:
            text = text.replace(old, new)
        return text

    def note(self, cls: str, name: str, target: str, args: tuple[Any, ...]) -> None:
        shown = []
        for arg in args:
            if isinstance(arg, str) and arg.lstrip().startswith("<"):
                shown.append("\n" + arg.rstrip() + "\n")
            elif type(arg).__module__ == "libvirt":
                shown.append(f"<{type(arg).__name__} {_target(arg)}>")
            else:
                shown.append(repr(arg))
        with self._lock:
            self.calls.append(self.normalize(f"{cls}.{name}[{target}]({', '.join(shown)})"))

    def note_exec(self, args: Any) -> None:
        argv = [str(a) for a in args] if isinstance(args, (list, tuple)) else [str(args)]
        # Reading an image is not a change: a reorganised backend may read less.
        if (
            len(argv) > 1
            and argv[0].endswith("qemu-img")
            and argv[1] in ("info", "check", "map", "dd", "compare")
        ):
            return
        with self._lock:
            self.calls.append(self.normalize("exec " + " ".join(argv)))

    def take(self) -> list[str]:
        with self._lock:
            taken, self.calls = self.calls, []
        return taken


def _target(obj: Any) -> str:
    try:
        if isinstance(obj, libvirt.virConnect):
            return ""
        return str(obj.getName() if hasattr(obj, "getName") else obj.name())
    except Exception:
        return "?"


@contextmanager
def recording(monkeypatch: pytest.MonkeyPatch) -> Iterator[Recorder]:
    rec = Recorder()
    for cls in _CLASSES:
        for name in dir(cls):
            # Keepalives belong to the connection, opened whenever the first call comes.
            if name.startswith("_") or not _WRITES.match(name) or name == "setKeepAlive":
                continue
            original = getattr(cls, name)
            if not callable(original):
                continue

            def wrapper(
                self: Any,
                *args: Any,
                _o: Callable[..., Any] = original,
                _n: str = name,
                _c: str = cls.__name__,
                **kwargs: Any,
            ) -> Any:
                rec.note(_c, _n, _target(self), args + tuple(kwargs.values()))
                return _o(self, *args, **kwargs)

            monkeypatch.setattr(cls, name, functools.wraps(original)(wrapper))

    # Commands run on the host (qemu-img, setfacl...), with their arguments.
    original_popen = subprocess.Popen

    class RecordingPopen(original_popen):  # type: ignore[misc, valid-type]
        def __init__(self, args: Any, *rest: Any, **kwargs: Any) -> None:
            rec.note_exec(args)
            super().__init__(args, *rest, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", RecordingPopen)
    yield rec


def deterministic(monkeypatch: pytest.MonkeyPatch) -> None:
    """Same UUIDs and MAC addresses on every run."""
    import random

    rng = random.Random(7)  # noqa: S311 - repeatable on purpose
    monkeypatch.setattr(uuid, "uuid4", lambda: uuid.UUID(int=rng.getrandbits(128), version=4))
    random.seed(1)


def environment() -> str:
    """Versions that shape what is compared: the test driver, FastAPI and pydantic."""
    import fastapi
    import pydantic

    version = libvirt.getVersion()  # type: ignore[attr-defined]  # missing from the stubs
    return f"libvirt {version}, fastapi {fastapi.__version__}, pydantic {pydantic.VERSION}\n"


def same_environment() -> None:
    """Skip where the references were not taken: other versions answer differently.

    The references are taken on the development machine, the one that checks a
    reorganisation; a CI image with other versions of libvirt or pydantic
    words some answers differently without anything being wrong.
    """
    path = REFERENCES / "ENVIRONMENT"
    if WRITE:
        path.write_text(environment(), encoding="utf-8")
    elif path.exists() and path.read_text(encoding="utf-8") != environment():
        pytest.skip("references taken with other versions: " + path.read_text().strip())


def compare(name: str, text: str) -> None:
    path = REFERENCES / name
    if WRITE or not path.exists():
        if not WRITE:
            pytest.fail(f"no reference {name}: run with KVMSTUDIO_WRITE_REFERENCES=1")
        path.write_text(text, encoding="utf-8")
        return
    expected = path.read_text(encoding="utf-8")
    if text != expected:
        diff = "".join(
            difflib.unified_diff(
                expected.splitlines(keepends=True),
                text.splitlines(keepends=True),
                f"ref/{name}",
                "now",
                n=3,
            )
        )
        pytest.fail(f"{name} differs from its reference:\n{diff[:20000]}")
