"""A VM that moves while it runs, or with its snapshots (services.follow)."""

from __future__ import annotations

import contextlib
import errno
import re
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from kvmstudio.errors import ApiException
from kvmstudio.services import follow, nbd
from kvmstudio.services.patience import Patience
from kvmstudio.services.tasks import Cancelled, Task

BLOCK = nbd.BLOCK
A, B, C = (bytes([n]) * BLOCK for n in (1, 2, 3))
ZERO = bytes(BLOCK)


class Memory:
    """A disk served, in memory."""

    def __init__(self, content: bytes, cuts: int = 0) -> None:
        self.data, self.cuts = bytearray(content), cuts
        self.size = len(content)
        self.written: list[int] = []

    def read(self, at: int, count: int) -> bytes:
        if self.cuts:
            self.cuts -= 1
            raise ConnectionResetError("cut")
        return bytes(self.data[at : at + count])

    def write(self, at: int, data: bytes) -> None:
        self.data[at : at + len(data)] = data
        self.written.append(at // BLOCK)

    def clear(self, at: int, count: int) -> None:
        self.write(at, bytes(count))

    def flush(self) -> None:
        pass

    def close(self) -> None:
        pass

    def blocks(self) -> Iterator[tuple[int, bool]]:
        for n in range(-(-self.size // BLOCK)):
            yield n, any(self.data[n * BLOCK : (n + 1) * BLOCK])


class Vm:
    """One that writes between two passes, then shuts down when asked."""

    def __init__(self, now: bytes, snapshots: dict[str, bytes] | None = None) -> None:
        self.now, self.snapshots = Memory(now), snapshots or {}
        self.state = "running"
        self.writes: list[tuple[int, bytes]] = []
        self.last: tuple[int, bytes] | None = None
        self.started = 0

    @contextlib.contextmanager
    def read(self, _disk: int, snapshot: str, _task: Task) -> Iterator[list[follow.Layer]]:
        held = Memory(self.snapshots[snapshot]) if snapshot else self.now
        yield [follow.Layer(lambda: held)]
        if not snapshot and self.writes:
            self.now.write(*self.writes.pop(0))

    def shut_down(self) -> None:
        if self.last:
            self.now.write(*self.last)
        self.state = "shutoff"

    def start(self) -> None:
        self.state, self.started = "running", self.started + 1

    def feed(self, *, running: bool = True, left: int = 0) -> follow.Feed:
        return follow.Feed(
            states=[follow.State(name, name) for name in self.snapshots],
            left=left,
            running=running,
            read=self.read,
            state=lambda: self.state,
            shut_down=self.shut_down,
            start=self.start,
        )


class There:
    def __init__(self, size: int) -> None:
        self.disk = Memory(bytes(size))
        self.kept: dict[str, bytes] = {}
        self.finished = self.started = False
        self.fails = ""

    @contextlib.contextmanager
    def write(self, disk: int) -> Iterator[follow.Writer]:
        yield lambda: self.disk

    def snapshot(self, state: follow.State, task: Task) -> None:
        self.kept[state.name] = bytes(self.disk.data)

    def finish(self) -> None:
        if self.fails == "finish":
            raise ApiException(502, "pve.failed", "no")
        self.finished = True

    def start(self) -> None:
        if self.fails == "start":
            raise ApiException(502, "pve.failed", "no")
        self.started = True


def move(feed: follow.Feed, there: There, task: Task | None = None) -> list[str]:
    return follow.follow(task or Task("t", "copy"), "vm", feed, 1, there, Path())


@pytest.fixture(autouse=True)
def _soon(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(follow, "_POLL_S", 0.01)


def test_each_snapshot_is_taken_there_with_its_own_content() -> None:
    vm = Vm(A + B + C, {"one": A + ZERO + ZERO, "two": A + B + ZERO})
    vm.state = "shutoff"
    there = There(3 * BLOCK)
    told = move(vm.feed(running=False), there)
    assert there.kept == {"one": A + ZERO + ZERO, "two": A + B + ZERO}
    assert bytes(there.disk.data) == A + B + C
    # Each block is sent once.
    assert there.disk.written == [0, 1, 2]
    assert told == []
    assert there.finished
    assert not there.started


def test_what_a_running_vm_writes_follows_and_it_starts_there() -> None:
    vm = Vm(A + B + ZERO)
    vm.writes, vm.last = [(BLOCK, C)], (0, ZERO)
    there = There(3 * BLOCK)
    assert move(vm.feed(), there) == []
    assert bytes(there.disk.data) == ZERO + C + ZERO == bytes(vm.now.data)
    assert there.started
    assert vm.state == "shutoff"
    assert vm.started == 0


def test_the_vm_starts_again_when_its_move_fails_at_the_end() -> None:
    vm, there = Vm(A), There(BLOCK)
    there.fails = "finish"
    with pytest.raises(ApiException):
        move(vm.feed(), there)
    assert vm.state == "running"
    assert vm.started == 1


def test_a_vm_that_does_not_start_there_is_told_and_kept() -> None:
    vm, there = Vm(A), There(BLOCK)
    there.fails = "start"
    told = move(vm.feed(), there)
    assert told == [follow.NOT_STARTED]
    assert vm.state == "shutoff"


def test_the_wait_for_the_shutdown_can_be_cancelled() -> None:
    vm, there = Vm(A), There(BLOCK)
    task = Task("t", "copy")
    feed = vm.feed()
    feed.shut_down = task.cancel.set
    with pytest.raises(Cancelled):
        move(feed, there, task)
    assert vm.state == "running"
    assert vm.started == 0
    assert not there.finished


def test_a_connection_that_breaks_comes_back(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Patience, "wait", lambda _self, _exc: None)
    source, dest = Memory(A + B, cuts=2), Memory(bytes(2 * BLOCK))
    known: dict[int, str] = {}
    written = follow.bring(
        Task("t", "copy"),
        follow.Layer(lambda: source),
        lambda: dest,
        known,
        None,
        lambda _done, _size: None,
    )
    assert written == 2 * BLOCK
    assert bytes(dest.data) == A + B
    assert known == {0: nbd.digest(A), 1: nbd.digest(B)}


def test_a_server_whose_power_is_cut_gets_again_what_it_had_not_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(Patience, "wait", lambda _self, _exc: None)
    monkeypatch.setattr(follow, "_KEPT", 3)

    class Cut(Memory):
        """Loses what was not flushed, once in the middle and once before the end."""

        def __init__(self, size: int) -> None:
            super().__init__(bytes(size))
            self.kept, self.calls, self.flushes = bytes(size), 0, 0

        def write(self, at: int, data: bytes) -> None:
            self.calls += 1
            if self.calls == 6:
                self.power_cut()
            super().write(at, data)

        def flush(self) -> None:
            self.flushes += 1
            if self.flushes == 3:
                self.power_cut()
            self.kept = bytes(self.data)

        def power_cut(self) -> None:
            self.data[:] = self.kept
            raise ConnectionResetError("cut")

    content = b"".join(bytes([n + 1]) * BLOCK for n in range(8))
    dest = Cut(len(content))
    known: dict[int, str] = {}
    follow.bring(
        Task("t", "copy"),
        follow.Layer(lambda: Memory(content)),
        lambda: dest,
        known,
        None,
        lambda _done, _size: None,
    )
    assert dest.kept == content
    assert known == {n: nbd.digest(bytes([n + 1]) * BLOCK) for n in range(8)}


def test_a_disk_that_was_let_go_while_nothing_had_to_be_written_is_taken_again() -> None:
    class Idle(Memory):
        """Its server stops waiting during the long read of the second block."""

        broken = False

        def write(self, at: int, data: bytes) -> None:
            if at and not self.broken:
                self.broken = True
                raise BrokenPipeError("gone")
            super().write(at, data)

    class Slow(Memory):
        def read(self, at: int, count: int) -> bytes:
            if at:
                time.sleep(0.3)
            return super().read(at, count)

    content = b"a" * BLOCK + b"b" * BLOCK
    dest = Idle(bytes(len(content)))
    follow.bring(
        Task("t", "copy"),
        follow.Layer(lambda: Slow(content)),
        lambda: dest,
        {},
        None,
        lambda _done, _size: None,
        patience=0.1,
    )
    assert bytes(dest.data) == content


def test_a_full_disk_is_told_as_such() -> None:
    class Full(Memory):
        def write(self, at: int, data: bytes) -> None:
            raise OSError(errno.ENOSPC, "writing to file failed")

    with pytest.raises(ApiException) as refused:
        follow.bring(
            Task("t", "copy"),
            follow.Layer(lambda: Memory(A)),
            lambda: Full(ZERO),
            {},
            None,
            lambda _done, _size: None,
        )
    assert refused.value.code == "copy.no_space"


def test_digests_that_stop_on_the_way_do_not_stop_the_copy() -> None:
    source, dest = Memory(A + B + ZERO + C), Memory(A + A + A + A)
    known = {n: nbd.digest(A) for n in range(4)}

    def there() -> Iterator[tuple[int, str]]:
        yield 0, nbd.digest(A)
        yield 1, nbd.digest(B)
        raise ApiException(502, "pve.ssh_failed", "timed out")

    written = follow.bring(
        Task("t", "copy"),
        follow.Layer(lambda: source),
        lambda: dest,
        known,
        there(),
        lambda _done, _size: None,
    )
    assert bytes(dest.data) == A + B + ZERO + C
    assert dest.written == [1, 2, 3]
    assert written == 3 * BLOCK


def test_only_the_parts_that_differ_are_written() -> None:
    source, dest = Memory(A + B + C), Memory(C + C + C)
    known = {n: nbd.digest(C) for n in range(3)}
    parts = [(BLOCK - 4096, 8192)]
    written = follow.bring(
        Task("t", "copy"),
        follow.Layer(lambda: source, parts),
        lambda: dest,
        known,
        None,
        lambda _done, _size: None,
    )
    assert written == 8192
    assert bytes(dest.data) == C[4096:] + A[:4096] + B[:4096] + C[4096:] + C
    # What the two blocks hold is not known any more: the next pass writes them.
    assert known == {0: "?", 1: "?", 2: nbd.digest(C)}


def test_a_vm_that_cannot_be_asked_is_waited_for() -> None:
    vm, there = Vm(A), There(BLOCK)
    feed, released = vm.feed(), list[str]()

    def refused() -> None:
        vm.state = "shutoff"  # by hand, meanwhile
        raise ApiException(409, "esxi.no_tools", "no tools")

    feed.shut_down, feed.release = refused, lambda: released.append(vm.state)
    assert move(feed, there) == []
    assert there.started
    assert released == ["shutoff"]


def test_a_smaller_disk_is_refused() -> None:
    with pytest.raises(ApiException, match="smaller"):
        follow.bring(
            Task("t", "copy"),
            follow.Layer(lambda: Memory(A + B)),
            lambda: Memory(A),
            {},
            None,
            lambda _done, _size: None,
        )


def test_only_the_snapshots_the_vm_comes_from_go_with_it() -> None:
    rows = [
        (follow.State("1", "base"), None),
        (follow.State("2", "other"), "1"),
        (follow.State("3", "work", "note", True), "1"),
    ]
    line, left = follow.lineage(rows, "3")
    assert [s.name for s in line] == ["base", "work"]
    assert line[1] == follow.State("3", "work", "note", True)
    assert left == 1
    assert follow.lineage([], None) == ([], 0)


def test_a_snapshot_gets_the_closest_name_the_place_takes() -> None:
    pattern, taken = re.compile(r"[A-Za-z][A-Za-z0-9_-]+"), set[str]()

    def fit(name: str) -> str:
        return follow.fitting(name, pattern, taken, 40)

    assert fit("before-update") == "before-update"
    assert fit("before update") == "before-update-2"
    assert fit("2026-12-28 22:05") == "s-2026-12-28-22-05"
    assert fit("current") == "current-2"
    assert len(fit("x" * 90)) == 40
    assert len(fit("x" * 90)) <= 40


def test_a_disk_is_read_and_written_through_qemu(tmp_path: Path) -> None:
    from kvmstudio.backend.common import qemu_img, qemu_nbd

    pytest.importorskip("shutil").which("qemu-nbd") or pytest.skip("no qemu-nbd")
    file = tmp_path / "disk.qcow2"
    qemu_img.create_sized(file, 4 * BLOCK)
    with qemu_nbd.served(file, "qcow2", write=True) as socket:
        disk = follow.at(socket)()
        disk.write(BLOCK, A)
        disk.flush()
        disk.close()
    with qemu_nbd.served(file, "qcow2") as socket:
        disk = follow.at(socket)()
        assert dict(nbd.digests(disk)) == {0: "", 1: nbd.digest(A), 2: "", 3: ""}
        with pytest.raises(OSError, match=r"read-only|not permitted|could not"):
            disk.write(0, B)
        disk.close()
    base = file.rename(tmp_path / "base.qcow2")
    qemu_img.create_overlay(file, base, "qcow2")
    with qemu_nbd.served(file, "qcow2", write=True) as socket:
        disk = follow.at(socket)()
        disk.write(3 * BLOCK, B)
        disk.close()
    assert qemu_img.written_parts(file, "qcow2") == [(3 * BLOCK, BLOCK)]


def test_a_snapshot_says_that_its_memory_stayed_behind() -> None:
    assert follow.noted("text", ran=False) == "text"
    for text in ("", "text", "two\nlines"):
        noted = follow.noted(text, ran=True)
        assert noted.endswith(follow.RAN)
        assert follow.read_note(noted) == (text, True)
        # Taken elsewhere again, it says it once.
        assert follow.State("k", "n", *follow.read_note(noted)).text == noted
    assert follow.read_note("text") == ("text", False)
