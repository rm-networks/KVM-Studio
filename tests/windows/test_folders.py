"""The shared folders, asked for as the service in the guest does."""

from __future__ import annotations

import contextlib
import http.client
import os
import socket
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from lxml import etree

from kvmstudio.backend.common.webdav import Shares
from kvmstudio.backend.types import SharedFolder
from kvmstudio.backend.windows import local_socket
from kvmstudio.backend.windows.folders import HEAD, RETRY_S, Channel, Server
from kvmstudio.backend.windows.store import Machine

LOCK = (
    b'<?xml version="1.0"?><D:lockinfo xmlns:D="DAV:"><D:lockscope><D:exclusive/></D:lockscope>'
    b"<D:locktype><D:write/></D:locktype></D:lockinfo>"
)
Answer = tuple[int, dict[str, str], bytes]


class Guest:
    """What spice-webdavd does: a local port, every connection cut into frames."""

    def __init__(self, channel: socket.socket) -> None:
        self.channel = channel
        self.clients: dict[int, socket.socket] = {}
        self.sending = threading.Lock()
        self.port = socket.create_server(("127.0.0.1", 0))
        self.address = self.port.getsockname()
        for work in (self.accept, self.receive):
            threading.Thread(target=work, daemon=True).start()

    def accept(self) -> None:
        number = 0
        while True:
            try:
                client, _ = self.port.accept()
            except OSError:
                return
            number += 1
            self.clients[number] = client
            threading.Thread(target=self.forward, args=(number, client), daemon=True).start()

    def forward(self, number: int, client: socket.socket) -> None:
        while True:
            try:
                data = client.recv(0xFFFF)
            except OSError:
                data = b""
            with self.sending, contextlib.suppress(OSError):  # at the end of a test
                self.channel.sendall(HEAD.pack(number, len(data)) + data)
            if not data:
                return

    def receive(self) -> None:
        # On Windows, a channel closed at the end of a test is an error here.
        with contextlib.suppress(OSError), self.channel.makefile("rb") as frames:
            while head := frames.read(HEAD.size):
                number, size = HEAD.unpack(head)
                data = frames.read(size)
                if data:
                    self.clients[number].sendall(data)
                else:
                    self.clients[number].close()

    def ask(
        self, method: str, url: str, body: bytes | Iterator[bytes] | None = None, **headers: str
    ) -> Answer:
        link = http.client.HTTPConnection("127.0.0.1", self.address[1], timeout=10)
        named = {k.replace("_", "-"): v for k, v in headers.items()}
        link.request(method, url, body, named, encode_chunked=not isinstance(body, bytes | None))
        answer = link.getresponse()
        said = answer.status, dict(answer.getheaders()), answer.read()
        link.close()
        return said


@pytest.fixture
def shared(tmp_path: Path) -> Path:
    for name in ("work", "read", "secret"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "note.txt").write_text(name)
    return tmp_path


@pytest.fixture
def guest(shared: Path) -> Iterator[Guest]:
    ours, theirs = socket.socketpair()
    shares = Shares(
        [
            SharedFolder("Work", str(shared / "work"), read_only=False),
            SharedFolder("Read", str(shared / "read"), read_only=True),
        ]
    )
    threading.Thread(target=Channel(ours, shares).run, daemon=True).start()
    guest = Guest(theirs)
    yield guest
    guest.port.close()
    for end in (ours, theirs):
        end.shutdown(socket.SHUT_RDWR)
        end.close()


def wait_for(there: Callable[[], bool]) -> None:
    end = time.monotonic() + 10
    while not there():
        assert time.monotonic() < end
        time.sleep(0.02)


def names(answer: Answer) -> list[str]:
    status, _, body = answer
    assert status == 207
    return sorted(str(h.text) for h in etree.fromstring(body).iter("{DAV:}href"))


def test_the_folders_are_listed(guest: Guest) -> None:
    status, headers, _ = guest.ask("OPTIONS", "/")
    assert (status, headers["DAV"]) == (200, "1, 2")
    assert names(guest.ask("PROPFIND", "/", Depth="1")) == ["/", "/Read/", "/Work/"]
    assert names(guest.ask("PROPFIND", "/", Depth="0")) == ["/"]
    assert names(guest.ask("PROPFIND", "/work/", Depth="1")) == ["/Work/", "/Work/note.txt"]
    assert b"quota-available-bytes" in guest.ask("PROPFIND", "/Work/", Depth="0")[2]


def test_a_file_is_written_read_and_removed(guest: Guest, shared: Path) -> None:
    data = os.urandom(3_000_000)
    url = "/Work/%C3%A9t%C3%A9%20%2525.bin"
    assert guest.ask("PUT", url, data)[0] == 201
    assert (shared / "work" / "été %25.bin").read_bytes() == data
    assert guest.ask("GET", url)[2] == data
    assert url in names(guest.ask("PROPFIND", "/Work/", Depth="1"))
    status, headers, part = guest.ask("GET", url, Range="bytes=10-19")
    assert (status, part) == (206, data[10:20])
    assert headers["Content-Range"] == "bytes 10-19/3000000"
    assert guest.ask("GET", url, Range="bytes=-5")[2] == data[-5:]
    assert guest.ask("GET", url, Range="bytes=3000000-")[0] == 416
    # In pieces of an unknown total, as Linux file managers send.
    assert guest.ask("PUT", url, iter([b"a" * 70_000, b"b"]), Transfer_Encoding="chunked")[0] == 204
    assert (shared / "work" / "été %25.bin").read_bytes() == b"a" * 70_000 + b"b"
    assert guest.ask("DELETE", url)[0] == 204
    assert guest.ask("GET", url)[0] == 404
    assert os.listdir(shared / "work") == ["note.txt"]


def test_folders_are_made_moved_and_copied(guest: Guest, shared: Path) -> None:
    work = shared / "work"
    assert guest.ask("MKCOL", "/Work/a")[0] == 201
    assert guest.ask("MKCOL", "/Work/a")[0] == 405
    assert guest.ask("MKCOL", "/Work/none/a")[0] == 409
    assert guest.ask("PUT", "/Work/a/x", b"1")[0] == 201
    there = f"http://localhost:{guest.address[1]}/Work/b"
    assert guest.ask("COPY", "/Work/a", Destination=there)[0] == 201
    assert guest.ask("MOVE", "/Work/a", Destination=there, Overwrite="F")[0] == 412
    assert guest.ask("MOVE", "/Work/a", Destination=there)[0] == 204
    assert guest.ask("COPY", "/Work/b", Destination=there + "/c")[0] == 403
    assert sorted(p.name for p in work.iterdir()) == ["b", "note.txt"]
    assert guest.ask("DELETE", "/Work/b")[0] == 204
    assert guest.ask("MOVE", "/Work/note.txt", Destination="/Work/Note.txt")[0] == 201
    assert os.listdir(work) == ["Note.txt"]


def test_nothing_changes_in_a_folder_only_read(guest: Guest, shared: Path) -> None:
    assert guest.ask("GET", "/Read/note.txt")[2] == b"read"
    asked: tuple[tuple[str, str, dict[str, str]], ...] = (
        ("PUT", "/Read/new", {}),
        ("PUT", "/Read/note.txt", {}),
        ("DELETE", "/Read/note.txt", {}),
        ("MKCOL", "/Read/new", {}),
        ("MOVE", "/Read/note.txt", {"Destination": "/Work/taken"}),
        ("MOVE", "/Work/note.txt", {"Destination": "/Read/note.txt"}),
        ("COPY", "/Work/note.txt", {"Destination": "/Read/new"}),
        ("DELETE", "/Work/", {}),
        ("PUT", "/new", {}),
        ("MKCOL", "/new", {}),
        ("DELETE", "/", {}),
    )
    for method, url, headers in asked:
        assert guest.ask(method, url, None, **headers)[0] in (403, 404), (method, url)
    assert guest.ask("LOCK", "/Read/new", LOCK)[0] == 403
    assert guest.ask("PROPPATCH", "/Read/note.txt")[0] == 403
    assert os.listdir(shared / "read") == ["note.txt"]
    assert (shared / "work" / "note.txt").read_text() == "work"


def link(path: Path, target: Path) -> None:
    try:
        path.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        if sys.platform != "win32":
            raise
        pytest.skip("making a link takes an administrator here")


def joint(path: Path, folder: Path) -> None:
    """The link to a folder that anyone can make on Windows."""
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(folder), str(path))
    else:
        path.symlink_to(folder)


@pytest.mark.parametrize(
    "url",
    ["/Work/../secret/note.txt", "/Work/%2e%2e/secret/note.txt", "/Work/..%2fsecret%2fnote.txt",
     "/Work//../secret/note.txt", "/secret/note.txt", "/Work/%00", "//etc/passwd",
     "/Work/way/note.txt", "/Work/direct", "/Work/joint/note.txt", "/Work/joint", "/Work/%ff"],
)  # fmt: skip
def test_nothing_outside_is_reached(guest: Guest, shared: Path, url: str) -> None:
    link(shared / "work" / "way", shared / "secret")
    link(shared / "work" / "direct", shared / "secret" / "note.txt")
    joint(shared / "work" / "joint", shared / "secret")
    for method in ("GET", "PROPFIND", "PUT", "DELETE", "LOCK", "MOVE", "COPY"):
        body = LOCK if method == "LOCK" else b"changed" if method == "PUT" else None
        status = guest.ask(method, url, body, Destination="/Work/taken", Depth="1")[0]
        assert status in (400, 403, 404), (method, status)
        if method in ("MOVE", "COPY"):
            assert guest.ask(method, "/Work/note.txt", Destination=url)[0] in (400, 403, 404)
    assert (shared / "secret" / "note.txt").read_text() == "secret"
    assert names(guest.ask("PROPFIND", "/Work/", Depth="1")) == ["/Work/", "/Work/note.txt"]


def test_a_copied_folder_leaves_what_is_outside(guest: Guest, shared: Path) -> None:
    (shared / "work" / "a").mkdir()
    link(shared / "work" / "a" / "way", shared / "secret")
    joint(shared / "work" / "a" / "joint", shared / "secret")
    link(shared / "work" / "a" / "own", Path("..", "note.txt"))
    assert guest.ask("COPY", "/Work/a", Destination="/Work/b")[0] == 201
    assert os.listdir(shared / "work" / "b") == ["own"]
    assert guest.ask("GET", "/Work/b/own")[2] == b"work"
    # What is removed is the link.
    assert guest.ask("DELETE", "/Work/a")[0] == 204
    assert (shared / "secret" / "note.txt").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="names of Windows")
@pytest.mark.parametrize("name", ["note.txt::$DATA", "note.txt:x", "CON", "nul.txt", "note.txt.",
                                  "..%5csecret%5cnote.txt", "C:%5cWindows%5cwin.ini"])  # fmt: skip
def test_names_that_are_not_files_on_windows(guest: Guest, name: str) -> None:
    assert guest.ask("GET", f"/Work/{name}")[0] == 404
    assert guest.ask("PUT", f"/Work/{name}", b"x")[0] == 404


def test_a_lock_keeps_others_away(guest: Guest) -> None:
    status, headers, body = guest.ask("LOCK", "/Work/new", LOCK, Timeout="Second-3600")
    assert status == 201
    token = headers["Lock-Token"]
    assert token.strip("<>").encode() in body
    assert guest.ask("PUT", "/Work/new", b"x")[0] == 423
    assert guest.ask("LOCK", "/Work/new", LOCK)[0] == 423
    assert guest.ask("PUT", "/Work/new", b"x", If=f"({token})")[0] == 204
    assert guest.ask("LOCK", "/Work/new", If=f"({token})")[0] == 200
    assert guest.ask("UNLOCK", "/Work/new", Lock_Token=token)[0] == 204
    assert guest.ask("PUT", "/Work/new", b"y")[0] == 204


def test_windows_sets_the_date_of_a_file(guest: Guest, shared: Path) -> None:
    body = (
        b'<?xml version="1.0"?><D:propertyupdate xmlns:D="DAV:" '
        b'xmlns:Z="urn:schemas-microsoft-com:">'
        b"<D:set><D:prop><Z:Win32LastModifiedTime>Tue, 01 Oct 2024 10:00:00 GMT"
        b"</Z:Win32LastModifiedTime><Z:Win32FileAttributes>00000020</Z:Win32FileAttributes>"
        b"</D:prop></D:set></D:propertyupdate>"
    )
    status, _, said = guest.ask("PROPPATCH", "/Work/note.txt", body)
    assert status == 207
    assert b"200 OK" in said
    assert (shared / "work" / "note.txt").stat().st_mtime == 1727776800


def test_a_document_that_grows_is_refused(guest: Guest, shared: Path) -> None:
    bomb = (
        b'<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa"><!ENTITY f SYSTEM "file:///etc/passwd">]>'
        b"<x>&a;&f;</x>"
    )
    assert b"root:" not in guest.ask("PROPFIND", "/Work/", bomb)[2]
    assert guest.ask("PROPFIND", "/Work/", b"<x>" + b"a" * 300_000)[0] == 413
    assert guest.ask("PROPFIND", "/Work/", b"<x")[0] == 400


def test_a_copy_that_is_cut_leaves_the_file(guest: Guest, shared: Path) -> None:
    link = socket.create_connection(guest.address)
    link.sendall(b"PUT /Work/note.txt HTTP/1.1\r\nHost: x\r\nContent-Length: 1000\r\n\r\nabc")
    wait_for(lambda: len(os.listdir(shared / "work")) == 2)
    link.close()
    wait_for(lambda: os.listdir(shared / "work") == ["note.txt"])
    assert (shared / "work" / "note.txt").read_text() == "work"
    assert guest.ask("GET", "/Work/note.txt")[2] == b"work"


def test_several_at_once(guest: Guest) -> None:
    data = {n: os.urandom(1_500_000) for n in range(8)}
    failed: list[int] = []

    def go(n: int) -> None:
        if (
            guest.ask("PUT", f"/Work/f{n}", data[n])[0] != 201
            or guest.ask("GET", f"/Work/f{n}")[2] != data[n]
        ):
            failed.append(n)

    threads = [threading.Thread(target=go, args=(n,)) for n in data]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert failed == []


def test_a_connection_serves_many_requests(guest: Guest) -> None:
    link = http.client.HTTPConnection("127.0.0.1", guest.address[1], timeout=10)
    for _ in range(3):
        for url, status in (("/Work/none", 404), ("/Work/note.txt", 200)):
            link.request("GET", url)
            answer = link.getresponse()
            answer.read()
            assert answer.status == status
    link.close()


def test_a_vm_started_again_at_once_has_one_connection(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """As when it goes back to a snapshot: the former connection is not made again."""
    ends: list[tuple[socket.socket, socket.socket]] = []
    there = True

    def connect(path: Path) -> socket.socket:
        if not there:
            raise ConnectionRefusedError
        ends.append(socket.socketpair())
        return ends[-1][0]

    monkeypatch.setattr(local_socket, "connect", connect)
    machine = Machine("a", "a", 64, 1, "q35", folders=[SharedFolder("Work", str(tmp_path), False)])
    server = Server()
    server.start(machine, tmp_path)
    wait_for(lambda: len(ends) == 1)
    there = False
    ends[0][1].close()  # QEMU ends, and the connection is tried again a little later
    time.sleep(RETRY_S / 5)
    server.stop("a")
    there = True
    server.start(machine, tmp_path)
    time.sleep(RETRY_S * 1.5)
    assert len(ends) == 2
    server.stop("a")
    for pair in ends:
        for end in pair:
            end.close()
