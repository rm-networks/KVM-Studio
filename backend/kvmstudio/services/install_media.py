"""What an installation image holds: which system, in which editions.

Only read. The label of the image says what kind it is. The files of a Windows
one are on UDF, which the tools of Linux do not extract: the little of it that
is needed is read here.
"""

from __future__ import annotations

import re
import struct
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, Literal
from xml.etree import ElementTree

from ..errors import ApiException

System = Literal["windows11", "windows10", "windows-server", "ubuntu", "debian", "fedora"]
LINUX: tuple[System, ...] = ("ubuntu", "debian", "fedora")

SECTOR = 2048
# The first build of Windows 11.
_WINDOWS_11 = 22000
# More than any Windows image says of itself.
_MAX_TEXT = 8 << 20
_UBUNTU = re.compile(r"^Ubuntu-Server (\d\d)\.(\d\d)\S*( LTS)? amd64$")
_DEBIAN = re.compile(r"^Debian (\d\d)\.(\d+)\.\d+ amd64 n$")
_FEDORA = re.compile(r"^Fedora-S-dvd-x86_64-(\d\d)$")


@dataclass(frozen=True, slots=True)
class Edition:
    index: int
    name: str
    language: str


@dataclass(frozen=True, slots=True)
class Media:
    system: System
    name: str
    editions: list[Edition] = field(default_factory=list)
    # The name of the volume, which some installers are told to look for.
    label: str = ""


def read_media(iso: Path) -> Media:
    """What the image installs, when it is one that can be installed unattended."""
    try:
        with iso.open("rb") as file:
            file.seek(16 * SECTOR)
            start = file.read(SECTOR)
            if start[1:6] != b"CD001":
                raise _unknown(iso)
            label = start[40:72].decode("ascii", "replace").strip()
            if found := _UBUNTU.match(label):
                if int(found[1]) < 22:
                    raise _unknown(iso)
                return Media("ubuntu", label.removesuffix(" amd64"), label=label)
            if found := _DEBIAN.match(label):
                if int(found[1]) < 12:
                    raise _unknown(iso)
                return Media("debian", f"Debian {found[1]}.{found[2]}", label=label)
            if found := _FEDORA.match(label):
                if int(found[1]) < 42:
                    raise _unknown(iso)
                return Media("fedora", f"Fedora Server {found[1]}", label=label)
            return _windows(file, iso)
    except (OSError, struct.error, ValueError, IndexError, ElementTree.ParseError) as exc:
        raise _unknown(iso) from exc


def _unknown(iso: Path) -> ApiException:
    return ApiException(422, "easy.unknown_media", f"{iso.name} is not a supported system")


def _windows(file: BinaryIO, iso: Path) -> Media:
    disc = _Udf(file)
    sources = disc.folder(disc.folder(disc.root)["sources"])
    image = sources.get("install.wim") or sources.get("install.esd")
    if image is None:
        raise _unknown(iso)
    extents = disc.extents(image)
    header = disc.read(extents, 0, 208)
    if header[:8] != b"MSWIM\0\0\0":
        raise _unknown(iso)
    size, offset = struct.unpack_from("<QQ", header, 72)
    size &= (1 << 56) - 1
    if size > _MAX_TEXT:
        raise _unknown(iso)
    return described(disc.read(extents, offset, size).decode("utf-16"))


def described(text: str) -> Media:
    """From what a Windows image says of itself."""
    editions, system, build = [], "", 0
    for image in ElementTree.fromstring(text).iter("IMAGE"):  # noqa: S314 (no entity is read)
        about = image.find("WINDOWS")
        if about is None or about.findtext("ARCH") != "9":
            continue
        name = image.findtext("DISPLAYNAME") or image.findtext("NAME") or ""
        language = about.findtext("LANGUAGES/DEFAULT") or "en-US"
        editions.append(Edition(int(image.get("INDEX", "0")), name, language))
        system = about.findtext("INSTALLATIONTYPE") or ""
        build = int(about.findtext("VERSION/BUILD") or 0)
    if not editions:
        raise ValueError("no edition for this processor")
    if system.startswith("Server"):
        return Media("windows-server", "Windows Server", editions)
    if build >= _WINDOWS_11:
        return Media("windows11", "Windows 11", editions)
    return Media("windows10", "Windows 10", editions)


class _Udf:
    """The files of a UDF image as Microsoft writes them: one partition, no fragments of names."""

    def __init__(self, file: BinaryIO) -> None:
        self._file = file
        anchor = self._sectors(256)
        if struct.unpack_from("<H", anchor)[0] != 2:
            raise ValueError("not a UDF image")
        length, at = struct.unpack_from("<II", anchor, 16)
        self._start, files = 0, 0
        for sector in range(at, at + min(length // SECTOR, 64)):
            block = self._sectors(sector)
            kind = struct.unpack_from("<H", block)[0]
            if kind == 5:
                self._start = struct.unpack_from("<I", block, 188)[0]
            elif kind == 6:
                files = struct.unpack_from("<I", block, 252)[0]
            elif kind == 8:
                break
        self.root = struct.unpack_from("<I", self._block(files), 404)[0]

    def _sectors(self, number: int) -> bytes:
        self._file.seek(number * SECTOR)
        return self._file.read(SECTOR)

    def _block(self, number: int) -> bytes:
        return self._sectors(self._start + number)

    def extents(self, entry: int) -> list[tuple[int, int]]:
        """Where a file is: the length and the place of each part of it, in bytes."""
        block = self._block(entry)
        kind, flags = struct.unpack_from("<H", block)[0], struct.unpack_from("<H", block, 34)[0]
        head = {261: 176, 266: 216}[kind]
        size = struct.unpack_from("<Q", block, 56)[0]
        attributes, length = struct.unpack_from("<II", block, head - 8)
        at = head + attributes
        if flags & 7 == 3:  # small enough to be in the entry itself
            return [(size, (self._start + entry) * SECTOR + at)]
        step = {0: 8, 1: 16}[flags & 7]
        found = []
        for place in range(at, at + length, step):
            part, sector = struct.unpack_from("<II", block, place)
            part = min(part & 0x3FFFFFFF, size)
            found.append((part, (self._start + sector) * SECTOR))
            size -= part
        return found

    def read(self, extents: list[tuple[int, int]], offset: int, length: int) -> bytes:
        data = b""
        for size, at in extents:
            if offset < size and length > 0:
                self._file.seek(at + offset)
                data += self._file.read(min(length, size - offset))
                length -= min(length, size - offset)
                offset = 0
            else:
                offset -= size
        return data

    def folder(self, entry: int) -> dict[str, int]:
        """The entry of each file of a folder, by its name in lower case."""
        extents = self.extents(entry)
        return dict(_names(self.read(extents, 0, min(sum(e[0] for e in extents), _MAX_TEXT))))


def _names(data: bytes) -> Iterator[tuple[str, int]]:
    at = 0
    while at + 38 <= len(data):
        length = data[at + 19]
        entry = struct.unpack_from("<I", data, at + 24)[0]
        name_at = at + 38 + struct.unpack_from("<H", data, at + 36)[0]
        raw = data[name_at : name_at + length]
        if length:
            coding = "utf-16-be" if raw[0] == 16 else "latin-1"
            yield raw[1:].decode(coding).lower(), entry
        at = (name_at + length + 3) // 4 * 4
