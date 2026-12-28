"""Folders of this computer, for the guest of a VM, over WebDAV.

The requests come from the guest: whatever it asks, only what is really inside a
shared folder is read or written, links that lead out of it included.
"""

from __future__ import annotations

import contextlib
import email.utils
import errno
import mimetypes
import os
import secrets
import shutil
import stat
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import BinaryIO, ClassVar
from urllib.parse import quote, unquote, urlsplit

from lxml import etree

from ..types import SharedFolder

BLOCK = 256 * 1024
MAX_XML = 256 * 1024
MAX_LOCKS = 4096
LOCK_S = 600
DAV = "{DAV:}"
WIN32 = "{urn:schemas-microsoft-com:}"
_WIN32_TIMES = {f"{WIN32}Win32LastModifiedTime": 1, f"{WIN32}Win32LastAccessTime": 0}
_PARTIAL = ".kvmstudio-"
# Names that lead elsewhere than a file on Windows: devices, streams, trailing dots.
_DEVICES = frozenset(
    ["con", "prn", "aux", "nul", "conin$", "conout$"]
    + [f"{name}{n}" for name in ("com", "lpt") for n in "0123456789¹²³"]
)


class Refused(Exception):
    def __init__(self, status: HTTPStatus) -> None:
        super().__init__(status.phrase)
        self.status = status


@dataclass(frozen=True, slots=True)
class Place:
    """What a request is about. No share: the list of the shared folders."""

    share: SharedFolder | None
    names: tuple[str, ...]
    path: Path

    @property
    def key(self) -> str:
        return os.path.normcase(self.path)

    @property
    def is_share(self) -> bool:
        return not self.names


@dataclass(slots=True)
class Lock:
    path: str
    until: float


@dataclass(slots=True)
class Shares:
    """The folders of a VM, and what its guest locked there."""

    folders: list[SharedFolder]
    locks: dict[str, Lock] = field(default_factory=dict)
    guard: threading.Lock = field(default_factory=threading.Lock)

    def place(self, url: str) -> Place:
        path = urlsplit(url).path
        try:
            names = [unquote(n, errors="strict") for n in path.split("/") if n]
        except UnicodeDecodeError as exc:
            raise Refused(HTTPStatus.BAD_REQUEST) from exc
        if not names:
            return Place(None, (), Path())
        share = next((f for f in self.folders if f.name.casefold() == names[0].casefold()), None)
        if share is None or not all(_plain(n) for n in names[1:]):
            raise Refused(HTTPStatus.NOT_FOUND)
        root = Path(share.path)
        found = root.joinpath(*names[1:])
        if not _inside(root, found):
            raise Refused(HTTPStatus.NOT_FOUND)
        return Place(share, tuple(names[1:]), found)

    def writable(self, place: Place, tokens: str, *, below: bool = False) -> None:
        """Refuse what may not be changed, or what someone else in the guest locked."""
        if place.share is None or place.share.read_only:
            raise Refused(HTTPStatus.FORBIDDEN)
        now = time.monotonic()
        with self.guard:
            for token, lock in list(self.locks.items()):
                if lock.until < now:
                    del self.locks[token]
                elif token not in tokens and (
                    lock.path == place.key or (below and lock.path.startswith(place.key + os.sep))
                ):
                    raise Refused(HTTPStatus.LOCKED)

    def lock(self, place: Place) -> str:
        token = f"opaquelocktoken:{secrets.token_hex(16)}"
        with self.guard:
            if len(self.locks) >= MAX_LOCKS:
                raise Refused(HTTPStatus.INSUFFICIENT_STORAGE)
            self.locks[token] = Lock(place.key, time.monotonic() + LOCK_S)
        return token

    def refresh(self, place: Place, tokens: str) -> str:
        with self.guard:
            for token, lock in self.locks.items():
                if token in tokens and lock.path == place.key:
                    lock.until = time.monotonic() + LOCK_S
                    return token
        raise Refused(HTTPStatus.PRECONDITION_FAILED)

    def unlock(self, tokens: str) -> None:
        with self.guard:
            for token in [t for t in self.locks if t in tokens]:
                del self.locks[token]


def _plain(name: str) -> bool:
    """A name of a file and nothing else, on this system."""
    if name in ("", ".", "..") or "/" in name or "\0" in name or name.startswith(_PARTIAL):
        return False
    if sys.platform != "win32":
        return True
    return (
        not any(c in '\\:*?"<>|' or ord(c) < 32 for c in name)
        and name[-1] not in ". "
        and name.split(".")[0].rstrip().casefold() not in _DEVICES
    )


def _inside(root: Path, path: Path) -> bool:
    """Whether a path really is in the folder, once every link is followed."""
    try:
        return path.resolve().is_relative_to(root.resolve(strict=True))
    except (OSError, RuntimeError):
        return False


def _is_link(path: Path) -> bool:
    if path.is_symlink():
        return True
    junction = getattr(path, "is_junction", None)  # Python 3.12, which the Windows version has
    return junction is not None and bool(junction())


def _copy(source: Path, target: Path, root: Path) -> None:
    """A link stays a link; what leads out of the shared folder is left there."""

    def outside(folder: str, names: list[str]) -> list[str]:
        paths = [Path(folder, n) for n in names]
        return [p.name for p in paths if _is_link(p) and not _inside(root, p)]

    if source.is_dir():
        shutil.copytree(source, target, symlinks=True, ignore=outside)
    else:
        shutil.copy2(source, target)


def _status(exc: OSError) -> HTTPStatus:
    if isinstance(exc, FileNotFoundError | NotADirectoryError):
        return HTTPStatus.NOT_FOUND
    if isinstance(exc, PermissionError):
        return HTTPStatus.FORBIDDEN
    if isinstance(exc, FileExistsError | IsADirectoryError):
        return HTTPStatus.METHOD_NOT_ALLOWED
    if exc.errno in (errno.ENOSPC, errno.EDQUOT):
        return HTTPStatus.INSUFFICIENT_STORAGE
    return HTTPStatus.INTERNAL_SERVER_ERROR


def _etag(info: os.stat_result) -> str:
    return f'"{info.st_mtime_ns:x}-{info.st_size:x}"'


def _iso(seconds: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


def _span(header: str, size: int) -> tuple[int, int] | None:
    """The first and last bytes asked for; None for the whole file."""
    unit, _, asked = header.partition("=")
    if unit.strip() != "bytes" or "," in asked:
        return None
    first, _, last = asked.strip().partition("-")
    try:
        if not first:
            start, end = max(0, size - int(last)), size - 1
        else:
            start, end = int(first), min(int(last), size - 1) if last else size - 1
    except ValueError:
        return None
    if start < 0 or start > end:
        raise Refused(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
    return start, end


class Handler(BaseHTTPRequestHandler):
    """The requests of one connection of the guest."""

    protocol_version = "HTTP/1.1"
    server_version = "KVM-Studio"
    sys_version = ""

    def __init__(self, shares: Shares, reader: BinaryIO, writer: BinaryIO) -> None:
        self.shares = shares
        self._reader, self._writer = reader, writer
        super().__init__(None, ("guest", 0), None)  # type: ignore[arg-type]

    def setup(self) -> None:
        self.rfile = self._reader  # type: ignore[assignment]
        self.wfile = self._writer  # type: ignore[assignment]

    def finish(self) -> None:
        """The channel closes what it opened."""

    def log_message(self, format: str, *args: object) -> None:
        """The files of the person are nobody's business."""

    def __getattr__(self, name: str) -> object:
        # BaseHTTPRequestHandler looks for do_GET, do_PROPFIND...
        if name.startswith("do_") and name[3:] in self.METHODS:
            return lambda: self._answer(name[3:])
        raise AttributeError(name)

    def _answer(self, method: str) -> None:
        self._left = self._length()
        self._sent = False
        try:
            if self._left < 0:
                raise Refused(HTTPStatus.BAD_REQUEST)
            self.METHODS[method](self)
        except Refused as exc:
            self._fail(exc.status)
        except OSError as exc:
            self._fail(_status(exc))

    def _fail(self, status: HTTPStatus) -> None:
        if self._sent:  # cut in the middle of a file: only the end of the connection tells
            self.close_connection = True
            return
        # What was not read of the request would be taken for the next one.
        if self._left > MAX_XML:
            self.close_connection = True
        else:
            for _ in self._body():
                pass
        self._reply(status)

    # What came

    def _length(self) -> int:
        self._chunked = "chunked" in self.headers.get("Transfer-Encoding", "").casefold()
        if self._chunked:
            return sys.maxsize
        try:
            return int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return -1

    def _body(self) -> Iterator[bytes]:
        while self._left > 0:
            if self._chunked:
                try:
                    size = int(self.rfile.readline(1024).split(b";")[0].strip(), 16)
                except ValueError as exc:
                    raise ConnectionError("bad chunk") from exc
                if size <= 0:
                    while self.rfile.readline(1024).strip():
                        pass
                    self._left = 0
                    return
            else:
                size = self._left
            while size > 0:
                block = self.rfile.read(min(BLOCK, size))
                if not block:
                    self._left = 0
                    raise ConnectionError("the guest stopped")
                size -= len(block)
                if not self._chunked:
                    self._left -= len(block)
                yield block
            if self._chunked:
                self.rfile.readline(4)

    def _xml(self) -> etree._Element | None:
        data = b""
        for block in self._body():
            data += block
            if len(data) > MAX_XML:
                raise Refused(HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        if not data.strip():
            return None
        parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
        try:
            return etree.fromstring(data, parser)
        except etree.XMLSyntaxError as exc:
            raise Refused(HTTPStatus.BAD_REQUEST) from exc

    @property
    def _tokens(self) -> str:
        return self.headers.get("If", "") + self.headers.get("Lock-Token", "")

    def _place(self) -> Place:
        return self.shares.place(self.path)

    # What goes

    def _reply(
        self, status: HTTPStatus, body: bytes = b"", headers: dict[str, str] | None = None
    ) -> None:
        self._sent = True
        self.send_response(status)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        if self.close_connection:
            self.send_header("Connection", "close")
        if status != HTTPStatus.NO_CONTENT:
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _reply_xml(
        self, status: HTTPStatus, root: etree._Element, headers: dict[str, str] | None = None
    ) -> None:
        body = etree.tostring(root, xml_declaration=True, encoding="utf-8")
        kind = {"Content-Type": 'application/xml; charset="utf-8"'}
        self._reply(status, body, {**kind, **(headers or {})})

    # Methods

    def options(self) -> None:
        for _ in self._body():
            pass
        self._reply(
            HTTPStatus.OK,
            headers={"DAV": "1, 2", "MS-Author-Via": "DAV", "Allow": ", ".join(self.METHODS)},
        )

    def get(self) -> None:
        place = self._place()
        if place.share is None or place.path.is_dir():
            return self._reply(HTTPStatus.OK, headers={"Content-Type": "text/plain"})
        with place.path.open("rb") as file:
            info = os.fstat(file.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise Refused(HTTPStatus.FORBIDDEN)
            span = _span(self.headers.get("Range", ""), info.st_size) if info.st_size else None
            start, end = span or (0, info.st_size - 1)
            self._sent = True
            self.send_response(HTTPStatus.PARTIAL_CONTENT if span else HTTPStatus.OK)
            self.send_header("Content-Type", _kind(place.path))
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Last-Modified", email.utils.formatdate(info.st_mtime, usegmt=True))
            self.send_header("ETag", _etag(info))
            self.send_header("Accept-Ranges", "bytes")
            if span:
                self.send_header("Content-Range", f"bytes {start}-{end}/{info.st_size}")
            self.end_headers()
            if self.command == "HEAD":
                return None
            file.seek(start)
            left = end - start + 1
            while left > 0:
                block = file.read(min(BLOCK, left))
                if not block:  # shorter than it was
                    self.close_connection = True
                    return None
                self.wfile.write(block)
                left -= len(block)
        return None

    def put(self) -> None:
        place = self._place()
        self.shares.writable(place, self._tokens)
        if place.is_share or place.path.is_dir():
            raise Refused(HTTPStatus.METHOD_NOT_ALLOWED)
        if not place.path.parent.is_dir():
            raise Refused(HTTPStatus.CONFLICT)
        there = place.path.exists()
        if there and not os.access(place.path, os.W_OK):
            raise Refused(HTTPStatus.FORBIDDEN)
        # Beside it, then in its place: a copy that is cut leaves the file as it was.
        real = place.path.resolve()
        partial = real.with_name(_PARTIAL + secrets.token_hex(8))
        try:
            with partial.open("xb") as file:
                for block in self._body():
                    file.write(block)
            if there:
                shutil.copymode(real, partial)
            os.replace(partial, real)
        finally:
            partial.unlink(missing_ok=True)
        self._reply(
            HTTPStatus.NO_CONTENT if there else HTTPStatus.CREATED,
            headers={"ETag": _etag(place.path.stat())},
        )

    def mkcol(self) -> None:
        place = self._place()
        self.shares.writable(place, self._tokens)
        if self._left:
            raise Refused(HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
        if not place.path.parent.is_dir():
            raise Refused(HTTPStatus.CONFLICT)
        place.path.mkdir()
        self._reply(HTTPStatus.CREATED)

    def delete(self) -> None:
        place = self._place()
        self.shares.writable(place, self._tokens, below=True)
        if place.is_share:
            raise Refused(HTTPStatus.FORBIDDEN)
        _remove(place.path)
        self._reply(HTTPStatus.NO_CONTENT)

    def copy(self) -> None:
        self._transfer(move=False)

    def move(self) -> None:
        self._transfer(move=True)

    def _transfer(self, *, move: bool) -> None:
        source, target = self._place(), self.shares.place(self.headers.get("Destination", ""))
        if move:
            self.shares.writable(source, self._tokens, below=True)
        self.shares.writable(target, self._tokens, below=True)
        if source.is_share or target.is_share:
            raise Refused(HTTPStatus.FORBIDDEN)
        if not target.path.parent.is_dir():
            raise Refused(HTTPStatus.CONFLICT)
        source.path.lstat()
        same = target.path.exists() and target.path.samefile(source.path)
        if target.path.is_relative_to(source.path) and not same:
            raise Refused(HTTPStatus.FORBIDDEN)
        there = os.path.lexists(target.path) and not same
        if there and self.headers.get("Overwrite", "T").upper() == "F":
            raise Refused(HTTPStatus.PRECONDITION_FAILED)
        if same and not move:
            raise Refused(HTTPStatus.FORBIDDEN)
        if there:
            _remove(target.path)
        root = Path(source.share.path) if source.share else source.path
        if move:
            try:
                source.path.rename(target.path)
            except OSError as exc:
                if exc.errno != errno.EXDEV:
                    raise
                _copy(source.path, target.path, root)
                _remove(source.path)
        elif source.path.is_dir() and self.headers.get("Depth") == "0":
            target.path.mkdir()
        else:
            _copy(source.path, target.path, root)
        self._reply(HTTPStatus.NO_CONTENT if there else HTTPStatus.CREATED)

    def lock(self) -> None:
        place = self._place()
        asked = self._xml()
        created = False
        if asked is None:
            token = self.shares.refresh(place, self._tokens)
        else:
            self.shares.writable(place, "")
            if not place.path.exists():
                if not place.path.parent.is_dir():
                    raise Refused(HTTPStatus.CONFLICT)
                place.path.touch(exist_ok=False)
                created = True
            token = self.shares.lock(place)
        root = etree.Element(f"{DAV}prop", nsmap={"D": "DAV:"})
        active = etree.SubElement(etree.SubElement(root, f"{DAV}lockdiscovery"), f"{DAV}activelock")
        etree.SubElement(etree.SubElement(active, f"{DAV}locktype"), f"{DAV}write")
        etree.SubElement(etree.SubElement(active, f"{DAV}lockscope"), f"{DAV}exclusive")
        etree.SubElement(active, f"{DAV}depth").text = "0"
        etree.SubElement(active, f"{DAV}timeout").text = f"Second-{LOCK_S}"
        holder = etree.SubElement(active, f"{DAV}locktoken")
        etree.SubElement(holder, f"{DAV}href").text = token
        self._reply_xml(
            HTTPStatus.CREATED if created else HTTPStatus.OK, root, {"Lock-Token": f"<{token}>"}
        )

    def unlock(self) -> None:
        self.shares.unlock(self.headers.get("Lock-Token", ""))
        self._reply(HTTPStatus.NO_CONTENT)

    def proppatch(self) -> None:
        """Windows sets the dates of a file it copied; nothing else is kept."""
        place = self._place()
        asked = self._xml()
        self.shares.writable(place, self._tokens)
        info = place.path.stat()
        times = [info.st_atime, info.st_mtime]
        names = []
        for prop in asked.iterfind(f"{DAV}*/{DAV}prop/*") if asked is not None else ():
            names.append(str(prop.tag))
            if (index := _WIN32_TIMES.get(str(prop.tag))) is not None:
                with contextlib.suppress(TypeError, ValueError):
                    times[index] = email.utils.parsedate_to_datetime(prop.text or "").timestamp()
        if times != [info.st_atime, info.st_mtime]:
            os.utime(place.path, (times[0], times[1]))
        root = etree.Element(f"{DAV}multistatus", nsmap={"D": "DAV:"})
        answer = etree.SubElement(root, f"{DAV}response")
        etree.SubElement(answer, f"{DAV}href").text = _href(place, place.path.is_dir())
        found = etree.SubElement(answer, f"{DAV}propstat")
        props = etree.SubElement(found, f"{DAV}prop")
        for name in names:
            etree.SubElement(props, name)
        etree.SubElement(found, f"{DAV}status").text = "HTTP/1.1 200 OK"
        self._reply_xml(HTTPStatus.MULTI_STATUS, root)

    def propfind(self) -> None:
        self._xml()
        place = self._place()
        root = etree.Element(f"{DAV}multistatus", nsmap={"D": "DAV:"})
        if place.share is None:
            _describe(root, place, None)
        else:
            _describe(root, place, place.path.stat())
        # "infinity" is answered like 1, as many servers do.
        if self.headers.get("Depth") != "0":
            for child in self._children(place):
                with contextlib.suppress(OSError):
                    _describe(root, child, child.path.stat())
        self._reply_xml(HTTPStatus.MULTI_STATUS, root)

    def _children(self, place: Place) -> Iterator[Place]:
        if place.share is None:
            for folder in self.shares.folders:
                yield Place(folder, (), Path(folder.path))
            return
        if not place.path.is_dir():
            return
        root = Path(place.share.path)
        with os.scandir(place.path) as entries:
            for entry in entries:
                if not _plain(entry.name):
                    continue
                path = Path(entry.path)
                # Only a link can lead out of a folder that is inside.
                if _is_link(path) and not _inside(root, path):
                    continue
                yield Place(place.share, (*place.names, entry.name), path)

    METHODS: ClassVar[dict[str, Callable[[Handler], None]]] = {
        "OPTIONS": options,
        "GET": get,
        "HEAD": get,
        "PUT": put,
        "DELETE": delete,
        "MKCOL": mkcol,
        "COPY": copy,
        "MOVE": move,
        "PROPFIND": propfind,
        "PROPPATCH": proppatch,
        "LOCK": lock,
        "UNLOCK": unlock,
    }


def _kind(path: Path) -> str:
    return mimetypes.guess_type(path.name)[0] or "application/octet-stream"


def _href(place: Place, folder: bool) -> str:
    if place.share is None:
        return "/"
    path = "/" + "/".join(quote(n, safe="") for n in (place.share.name, *place.names))
    return path + "/" if folder else path


def _remove(path: Path) -> None:
    if path.is_dir() and not _is_link(path):
        shutil.rmtree(path)
    else:
        path.unlink()


def _describe(root: etree._Element, place: Place, info: os.stat_result | None) -> None:
    folder = info is None or stat.S_ISDIR(info.st_mode)
    answer = etree.SubElement(root, f"{DAV}response")
    etree.SubElement(answer, f"{DAV}href").text = _href(place, folder)
    found = etree.SubElement(answer, f"{DAV}propstat")
    prop = etree.SubElement(found, f"{DAV}prop")
    name = place.names[-1] if place.names else place.share.name if place.share else ""
    with contextlib.suppress(ValueError):  # a character XML does not have
        etree.SubElement(prop, f"{DAV}displayname").text = name
    kind = etree.SubElement(prop, f"{DAV}resourcetype")
    if folder:
        etree.SubElement(kind, f"{DAV}collection")
    if info is not None:
        etree.SubElement(prop, f"{DAV}creationdate").text = _iso(_born(info))
        etree.SubElement(prop, f"{DAV}getlastmodified").text = email.utils.formatdate(
            info.st_mtime, usegmt=True
        )
        if not folder:
            etree.SubElement(prop, f"{DAV}getcontentlength").text = str(info.st_size)
            etree.SubElement(prop, f"{DAV}getcontenttype").text = _kind(place.path)
            etree.SubElement(prop, f"{DAV}getetag").text = _etag(info)
        elif place.is_share:
            with contextlib.suppress(OSError):
                space = shutil.disk_usage(place.path)
                etree.SubElement(prop, f"{DAV}quota-available-bytes").text = str(space.free)
                etree.SubElement(prop, f"{DAV}quota-used-bytes").text = str(space.used)
    locks = etree.SubElement(prop, f"{DAV}supportedlock")
    entry = etree.SubElement(locks, f"{DAV}lockentry")
    etree.SubElement(etree.SubElement(entry, f"{DAV}lockscope"), f"{DAV}exclusive")
    etree.SubElement(etree.SubElement(entry, f"{DAV}locktype"), f"{DAV}write")
    etree.SubElement(found, f"{DAV}status").text = "HTTP/1.1 200 OK"


def _born(info: os.stat_result) -> float:
    return float(getattr(info, "st_birthtime", info.st_mtime))
