"""Whether a more recent KVM Studio exists (F-132).

One question at each start, then one a day, to the releases page of the project,
without a word about this computer, and none at all once Preferences say so. The answer only
gives version numbers, and which ones fix security problems: every address is made here.
"""

from __future__ import annotations

import contextlib
import json
import re
import ssl
import sys
import threading
import time
import urllib.request
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from .. import __version__
from ..config import state_dir
from ..errors import ApiException
from ..private_files import write_private

PROJECT = "https://github.com/rm-networks/KVM-Studio"
RELEASES = "https://api.github.com/repos/rm-networks/KVM-Studio/releases?per_page=20"
CHECK_S = 24 * 3600
# Opened again and again, it does not ask each time.
AGAIN_S = 3600
TIMEOUT_S = 10
MAX_ANSWER = 1024 * 1024
_TAG = re.compile(r"v?(\d{1,4}\.\d{1,4}\.\d{1,4})")
# The heading of the notes of a release that fixes security problems.
_SECURITY = re.compile(r"^#+ Security\s*$", re.MULTILINE)
_VERSION = re.compile(r'^__version__ = "([^"]+)"', re.MULTILINE)


def page_of(version: str) -> str:
    return f"{PROJECT}/releases/tag/v{version}"


def asset_of(version: str, name: str) -> str:
    return f"{PROJECT}/releases/download/v{version}/{name}"


def number(version: str) -> tuple[int, ...]:
    """1.2.10 comes after 1.2.9; what follows the three numbers does not count."""
    found = _TAG.match(version)
    return tuple(int(part) for part in found.group(1).split(".")) if found else ()


def trusted() -> ssl.SSLContext:
    """What this computer trusts. Windows gets most authorities the first time it meets
    them, which only itself can do: Python would refuse GitHub on a new computer."""
    if sys.platform == "win32":
        import truststore

        context: ssl.SSLContext = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        return context
    return ssl.create_default_context()


def fetch(url: str, most: int = MAX_ANSWER) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "kvm-studio"})  # noqa: S310
    with urllib.request.urlopen(request, timeout=TIMEOUT_S, context=trusted()) as answer:  # noqa: S310
        data: bytes = answer.read(most + 1)
    if len(data) > most:
        raise ValueError("the answer is too long")
    return data


@dataclass(frozen=True, slots=True)
class Known:
    # "" until the project answered once.
    latest: str = ""
    checked: float = 0.0
    # The version the person does not want to hear about.
    skipped: str = ""
    # A version after this one, the latest or one before it, fixes security problems.
    security: bool = False

    @property
    def newer(self) -> bool:
        return number(self.latest) > number(__version__)


def installed_version() -> str:
    """The version on the disk: another one once a package replaced it under us."""
    try:
        text = (Path(__file__).parents[1] / "__init__.py").read_text(encoding="utf-8")
    except OSError:
        return __version__
    found = _VERSION.search(text)
    return found.group(1) if found else __version__


class Updates:
    def __init__(self, path: Path | None = None) -> None:
        self._path = path or state_dir() / "update.json"
        self._lock = threading.Lock()
        self._asked = 0.0

    def known(self) -> Known:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            latest = _TAG.fullmatch(str(data["latest"]))
            return Known(
                latest.group(1) if latest else "",
                float(data["checked"]),
                str(data.get("skipped", "")),
                data.get("security") is True,
            )
        except (OSError, ValueError, KeyError, TypeError):
            return Known()

    def check(self) -> Known:
        """Ask now. A failure is told, and what was known stays."""
        with self._lock:
            self._asked = time.time()
            try:
                notes = {
                    tag.group(1): str(release.get("body"))
                    for release in json.loads(fetch(RELEASES))
                    if not (release["draft"] or release["prerelease"])
                    and (tag := _TAG.fullmatch(str(release["tag_name"])))
                }
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                raise ApiException(503, "update.unreachable", str(exc)) from exc
            if not notes:
                raise ApiException(502, "update.unreachable", "no version in the answer")
            security = any(
                _SECURITY.search(said.replace("\r", ""))
                for version, said in notes.items()
                if number(version) > number(__version__)
            )
            latest = max(notes, key=number)
            return self._keep(Known(latest, time.time(), self.known().skipped, security))

    def skip(self) -> Known:
        """The version known now is not proposed any more; the next one is."""
        with self._lock:
            known = self.known()
            return self._keep(replace(known, skipped=known.latest))

    def _keep(self, known: Known) -> Known:
        with contextlib.suppress(OSError):
            write_private(self._path, json.dumps(asdict(known)).encode())
        return known

    def check_if_due(self) -> None:
        """At the start, then once a day; not again within the hour after a failure."""
        now = time.time()
        pause = CHECK_S if self._asked else AGAIN_S
        if abs(now - self.known().checked) < pause or now - self._asked < AGAIN_S:
            return
        self.check()
