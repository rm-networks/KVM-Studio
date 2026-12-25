"""Snapshots renamed, lost and automatic (F-120), with real images where it matters."""

from __future__ import annotations

import subprocess
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import libvirt
import pytest
from fastapi.testclient import TestClient

from kvmstudio.backend.common import qemu_img
from kvmstudio.backend.linux.connection import LibvirtConnection
from kvmstudio.backend.types import Limits, Snapshot
from kvmstudio.services import auto_snapshots
from kvmstudio.services.activity import Activity
from kvmstudio.services.auto_snapshots import AutoSnapshots, Schedule
from kvmstudio.services.tasks import TaskRegistry

from .fake_backend import FakeBackend
from .helpers import AUTH, add_domain
from .helpers import domain_xml as make_xml
from .test_snapshots import take, url

HOUR = 3600


def qcow2(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    args = ["qemu-img", "create", "-q", "-f", "qcow2", str(path), "4M"]
    subprocess.run(args, check=True)  # noqa: S603
    return path


def test_a_snapshot_is_shown_under_another_name(
    lib_client: TestClient, conn: LibvirtConnection, define: list[libvirt.virDomain], library: Path
) -> None:
    dom = add_domain(conn, define, make_xml("S", [("disk", str(qcow2(library / "S/S.qcow2")))]))
    take(lib_client, dom, name="One", description="first")
    take(lib_client, dom, name="Two")

    def shown() -> list[tuple[Any, ...]]:
        found = lib_client.get(url(dom), headers=AUTH).json()
        return [(s["name"], s["label"], s["description"], s["current"]) for s in found]

    text = {"label": "  Avant la  mise à jour ", "description": "é <b>\nligne"}
    assert lib_client.patch(url(dom, "/One"), headers=AUTH, json=text).status_code == 204
    text = {"label": "Après", "description": ""}
    assert lib_client.patch(url(dom, "/Two"), headers=AUTH, json=text).status_code == 204
    assert shown() == [
        ("One", "Avant la mise à jour", "é <b>\nligne", False),
        ("Two", "Après", "", True),
    ]
    # Going back gives the VM the definition kept there: the next ones have no name of theirs.
    assert lib_client.post(url(dom, "/One/revert"), headers=AUTH).status_code == 204
    take(lib_client, dom, name="Three")
    assert {s[0]: s[1] for s in shown()} == {
        "One": "Avant la mise à jour", "Two": "Après", "Three": "",
    }  # fmt: skip
    text = {"label": "One", "description": "first"}
    lib_client.patch(url(dom, "/One"), headers=AUTH, json=text)
    assert shown()[0] == ("One", "", "first", False)
    assert lib_client.patch(url(dom, "/None"), headers=AUTH, json=text).status_code == 404


def test_snapshots_the_vm_does_not_know(
    lib_client: TestClient, conn: LibvirtConnection, define: list[libvirt.virDomain], library: Path
) -> None:
    disk = qcow2(library / "S/S.qcow2")
    dom = add_domain(conn, define, make_xml("S", [("disk", str(disk))]))
    base = url(dom).removesuffix("/snapshots") + "/lost-snapshots"
    assert lib_client.get(base, headers=AUTH).json() == []
    qemu_img.snapshot(disk, "create", "old one/é")
    (found,) = lib_client.get(base, headers=AUTH).json()
    assert (found["name"], found["size"]) == ("old one/é", 0)
    unknown = lib_client.delete(base, headers=AUTH, params={"name": "other"})
    assert unknown.status_code == 404
    gone = lib_client.delete(base, headers=AUTH, params={"name": "old one/é"})
    assert gone.status_code == 204
    assert qemu_img.snapshot_names(disk) == set()


class Lab:
    def __init__(self) -> None:
        self.backend = FakeBackend()
        self.backend.capabilities = replace(self.backend.capabilities, snapshots_with_memory=True)
        self.log, self.told = Activity(), list[str]()
        self.tasks = TaskRegistry(self.log)
        self.auto = AutoSnapshots(self.backend, self.tasks, self.log, self.told.append)
        self.now = time.time()

    def run(self) -> str | None:
        uuid = self.auto.run_due(self.now)
        while self.tasks.running():
            time.sleep(0.005)
        return uuid

    def snaps(self, uuid: str) -> list[Snapshot]:
        return self.backend.snapshots.all(uuid)


@pytest.fixture
def lab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Lab:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    made = Lab()
    # Taken at the time of the test, not at the one of the computer.
    real = made.backend.snapshots.take

    def at_that_time(uuid: str, name: str, *args: Any) -> dict[str, Any]:
        result = real(uuid, name, *args)
        vm = made.backend.state.vm(uuid)
        vm.snapshots[-1] = replace(vm.snapshots[-1], created=int(made.now))
        return result

    monkeypatch.setattr(made.backend.snapshots, "take", at_that_time)
    return made


def test_automatic_snapshots_come_and_go(lab: Lab) -> None:
    uuid = lab.backend.state.add_vm("Web", state="running").uuid
    assert lab.run() is None  # nothing was asked
    auto_snapshots.set_schedule(lab.backend, uuid, Schedule("hour", 2))
    lab.backend.snapshots.take(uuid, "by-hand", "")
    assert lab.run() == uuid
    assert lab.run() is None  # not due any more
    first = next(s.name for s in lab.snaps(uuid) if s.name != "by-hand")
    lab.backend.snapshots.describe(uuid, first, "Kept", "")
    for _ in range(4):
        lab.now += HOUR
        assert lab.run() == uuid
    names = [s.name for s in lab.snaps(uuid)]
    assert len(names) == 4  # the one by hand, the named one, and the last two
    assert {"by-hand", first} <= set(names)
    assert lab.told == [uuid] * 5
    entry = lab.log.latest(9)[0]
    assert (entry.kind, entry.who, entry.target, entry.error) == (
        "snapshot.auto", "auto", "Web", None,
    )  # fmt: skip

    lab.now += HOUR
    lab.backend.state.vm(uuid).state = "shutoff"
    assert lab.run() is None
    lab.backend.state.vm(uuid).state = "running"
    auto_snapshots.set_schedule(lab.backend, uuid, None)
    assert lab.run() is None


def test_no_automatic_snapshot_fills_the_disk(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    uuid = lab.backend.state.add_vm("Web", state="running").uuid
    auto_snapshots.set_schedule(lab.backend, uuid, Schedule("day", 1))
    full = Limits(True, [], False, False, free=3 * 1024**3, memory=2 * 1024**3)
    monkeypatch.setattr(lab.backend.snapshots, "limits", lambda _uuid: full)
    assert (lab.run(), lab.run()) == (None, None)
    assert lab.snaps(uuid) == []
    assert [e.error for e in lab.log.latest(9)] == ["snapshot.no_space"]  # said once


def test_a_snapshot_that_fails_is_told_and_waits(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    uuid = lab.backend.state.add_vm("Web", state="running").uuid
    auto_snapshots.set_schedule(lab.backend, uuid, Schedule("day", 1))

    def broken(*_args: Any) -> None:
        raise ValueError("something nobody thought of")

    with monkeypatch.context() as patch:
        patch.setattr(lab.backend.snapshots, "take", broken)
        assert (lab.run(), lab.run()) == (uuid, None)
    assert [e.error for e in lab.log.latest(9)] == ["task.failed"]
    lab.now += auto_snapshots.RETRY_S
    assert lab.run() == uuid
    assert len(lab.snaps(uuid)) == 1


def test_the_choice_is_kept_with_the_vm(
    lib_client: TestClient, conn: LibvirtConnection, define: list[libvirt.virDomain], library: Path
) -> None:
    dom = add_domain(conn, define, make_xml("S", [("disk", str(qcow2(library / "S/S.qcow2")))]))
    base = url(dom).removesuffix("/snapshots") + "/auto-snapshots"
    assert lib_client.get(base, headers=AUTH).json()["every"] is None
    body = {"every": "day", "keep": 5}
    assert lib_client.put(base, headers=AUTH, json=body).status_code == 204
    assert lib_client.get(base, headers=AUTH).json() == body
    assert lib_client.put(base, headers=AUTH, json={"every": "day", "keep": 0}).status_code == 422
    assert lib_client.put(base, headers=AUTH, json={"every": None}).status_code == 204
    assert lib_client.get(base, headers=AUTH).json()["every"] is None
    for text in ("", "month:3", "day:x", "day:0", "day:999", "day"):
        assert auto_snapshots.schedule_of({auto_snapshots.KEY: text}) is None
