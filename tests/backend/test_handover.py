"""A VM copied between two KVM Studio: each has its library, only requests go between them."""

from __future__ import annotations

import contextlib
import dataclasses
import io
import json
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from kvmstudio.backend.common import qemu_img
from kvmstudio.backend.common.storage import Storage
from kvmstudio.errors import ApiException
from kvmstudio.peers import transfer
from kvmstudio.peers.peers import PeerClient
from kvmstudio.services import patience
from kvmstudio.services.handover import IDLE_S, Handovers

from .answers import code
from .test_labs import Lab

MIB = 1024**2


class Link(PeerClient):
    """The connection to the other KVM Studio, which breaks when told to."""

    def __init__(self, there: Lab) -> None:
        super().__init__("bureau", 60443, "", "x", None)
        self.there = there
        self.breaks: list[str] = []
        self.asked: list[str] = []

    def _broken(self, path: str) -> bool:
        if self.breaks and self.breaks[0] in path:
            self.breaks.pop(0)
            return True
        return False

    def request(
        self, method: str, path: str, body: bytes | None = None, *, kind: str = "application/json"
    ) -> tuple[int, bytes]:
        self.asked.append(f"{method} {path}")
        answer = self.there.http.request(method, path, content=body, headers={"Content-Type": kind})
        if self._broken(path):  # it was done, but nobody knows
            raise ApiException(503, "pve.unreachable", "cut")
        return answer.status_code, answer.content

    @contextlib.contextmanager
    def stream(self, method: str, path: str) -> Iterator[Any]:
        self.asked.append(f"{method} {path}")
        answer = self.there.http.request(method, path)
        assert answer.status_code < 300, answer.text
        data = answer.content
        yield io.BytesIO(data[: len(data) // 2] if self._broken(path) else data)


class Two:
    def __init__(self, tmp_path: Path) -> None:
        self.here, self.there = Lab(tmp_path / "ici"), Lab(tmp_path / "là-bas")
        for lab in (self.here, self.there):
            lab.backend.storage = Storage()  # type: ignore[assignment]
        self.link = Link(self.there)
        peers = self.here.http.app.state.peers  # type: ignore[attr-defined]
        peers._sessions["p1"] = self.link

    def fill(self, lab: Lab, name: str) -> tuple[str, Path]:
        """A VM with something on its disk, and what is on it."""
        uuid = lab.add("", name)
        raw = lab.root.parent / f"{name}.raw"
        raw.write_bytes(bytes(range(256)) * (4 * 9 * 1024) + b"\0" * (3 * MIB))
        disk = Path(lab.backend.state.vm(uuid).disks[0].path or "")
        disk.parent.mkdir(exist_ok=True)
        _qemu("convert", "-O", "qcow2", str(raw), str(disk))
        return uuid, raw

    def copy(self, way: str, uuid: str, **more: Any) -> dict[str, Any]:
        body = {"uuid": uuid, "name": "Copie", **more}
        answer = self.here.http.post(f"/api/peers/p1/{way}", json=body)
        assert answer.status_code == 202, answer.text
        for _ in range(3000):
            task: dict[str, Any] = self.here.http.get(f"/api/tasks/{answer.json()['id']}").json()
            if task["state"] != "running":
                return task
            time.sleep(0.01)
        raise AssertionError("never ends")

    def nothing_left(self) -> bool:
        return not [p for lab in (self.here, self.there) for p in lab.root.rglob(".*")]


def _qemu(*args: str) -> None:
    exe = qemu_img.location or "qemu-img"
    subprocess.run([str(exe), *args], check=True, capture_output=True)  # noqa: S603


@pytest.fixture
def two(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Two:
    monkeypatch.setattr(transfer, "POLL_S", 0.01)
    monkeypatch.setattr(patience, "RETRY_S", 0.01)
    monkeypatch.setattr(transfer, "PIECE", 2 * MIB)
    monkeypatch.setattr("kvmstudio.services.handover.KEEP_FREE", 0)
    return Two(tmp_path)


@pytest.mark.parametrize("cut", [[], ["/disks/0?offset=0"]])
def test_a_vm_comes_from_the_other(two: Two, cut: list[str]) -> None:
    uuid, raw = two.fill(two.there, "Web")
    two.link.breaks = list(cut)
    task = two.copy("download", uuid)
    assert task["state"] == "done", task
    made = two.here.backend.state.vm(task["result"]["uuid"])
    assert (made.name, made.memory_mib) == ("Copie", 512)
    _qemu("compare", str(two.here.root / "Copie" / "Copie.qcow2"), str(raw))
    # Cut halfway, it went on from there.
    reads = [a for a in two.link.asked if a.startswith("GET /api/handover") and "offset" in a]
    assert len(reads) == (2 if cut else 1)
    assert reads[0].endswith("offset=0")
    assert two.nothing_left()
    assert two.there.backend.state.vm(uuid).name == "Web"


@pytest.mark.parametrize("cut", [[], ["offset=0", "offset=2097152"]])
def test_a_vm_goes_to_the_other(two: Two, cut: list[str]) -> None:
    uuid, raw = two.fill(two.here, "Web")
    (two.there.root / "Labo").mkdir()
    two.link.breaks = list(cut)
    task = two.copy("upload", uuid, folder="Labo")
    assert task["state"] == "done", task
    assert two.link.breaks == []
    assert "Copie" in {v.name for v in two.there.backend.vms.summaries()}
    _qemu("compare", str(two.there.root / "Labo" / "Copie" / "Copie.qcow2"), str(raw))
    assert two.nothing_left()


def test_what_changed_on_the_way_makes_no_vm(two: Two, monkeypatch: pytest.MonkeyPatch) -> None:
    uuid, _raw = two.fill(two.there, "Web")
    real = Link.stream

    @contextlib.contextmanager
    def damaged(self: Link, method: str, path: str) -> Iterator[Any]:
        with real(self, method, path) as answer:
            data = bytearray(answer.read())
            data[len(data) // 2] ^= 1
            yield io.BytesIO(bytes(data))

    monkeypatch.setattr(Link, "stream", damaged)
    task = two.copy("download", uuid)
    assert (task["state"], task["error_code"]) == ("failed", "handover.damaged")
    assert not (two.here.root / "Copie").exists()
    assert two.nothing_left()


def test_a_running_vm_or_a_taken_name_is_refused_at_once(two: Two) -> None:
    uuid, _raw = two.fill(two.there, "Web")
    two.there.backend.state.vm(uuid).state = "running"
    url, body = "/api/peers/p1/download", {"uuid": uuid, "name": "Copie"}
    assert code(two.here.http.post(url, json=body)) == "vm.not_shut_off"
    two.there.backend.state.vm(uuid).state = "shutoff"
    two.here.add("", "Copie")
    assert code(two.here.http.post(url, json=body)) == "vm.exists"
    mine, _raw = two.fill(two.here, "Mienne")
    sent = two.here.http.post("/api/peers/p1/upload", json={"uuid": mine, "name": "Web"})
    assert code(sent) == "vm.exists"
    assert two.nothing_left()


def test_an_older_kvm_studio_is_told_as_such(two: Two, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Link, "request", lambda *_a, **_k: (404, b'{"detail":"Not Found"}'))
    answer = two.here.http.post("/api/peers/p1/download", json={"uuid": "x", "name": "Copie"})
    assert code(answer) == "peer.too_old"


VM = {"name": "a", "ostype": "l26", "memory_mib": 512, "vcpus": 1, "uefi": False,
      "secure_boot": False, "tpm": False, "nics": [],
      "disks": [{"bus": "virtio", "size": 10 * MIB}]}  # fmt: skip


def _finish(lab: Lab, base: str, digest: str) -> dict[str, Any]:
    answer = lab.http.post(f"{base}/finish", json={"digests": [digest]})
    assert answer.status_code == 202, answer.text
    for _ in range(1000):
        task: dict[str, Any] = lab.http.get(f"/api/tasks/{answer.json()['id']}").json()
        if task["state"] != "running":
            return task
        time.sleep(0.01)
    raise AssertionError("never ends")


def test_a_disk_that_reads_another_file_is_refused(two: Two, tmp_path: Path) -> None:
    """The oldest trick: an image backed by a file of the computer that receives it."""
    import hashlib

    secret = tmp_path / "secret.raw"
    secret.write_bytes(b"s" * MIB)
    trap = tmp_path / "trap.qcow2"
    _qemu("create", "-f", "qcow2", "-b", str(secret), "-F", "raw", str(trap))
    http = two.there.http
    id_ = http.post("/api/handover/in", json={"vm": VM, "name": "Piège"}).json()["id"]
    base, data = f"/api/handover/in/{id_}", trap.read_bytes()
    assert http.put(f"{base}/disks/0?offset=0", content=data).status_code == 204
    task = _finish(two.there, base, hashlib.sha256(data).hexdigest())
    assert (task["state"], task["error_code"]) == ("failed", "import.unsafe_disk")
    assert not (two.there.root / "Piège").exists()
    assert two.nothing_left()


def test_a_guest_only_reads_disks_of_the_library(two: Two, tmp_path: Path) -> None:
    """As for a clone (F-103): neither a disk elsewhere, nor one based on a file elsewhere."""
    backend = two.there.backend
    config = two.there.http.app.state.context.config  # type: ignore[attr-defined]
    uuid, raw = two.fill(two.there, "Web")
    handovers = Handovers()
    handovers.close(handovers.give(backend, config, uuid, confined=True).id)

    disk = Path(backend.state.vm(uuid).disks[0].path or "")
    disk.unlink()
    outside = tmp_path / "outside.raw"
    raw.replace(outside)
    _qemu("create", "-f", "qcow2", "-b", str(outside), "-F", "raw", str(disk))
    with pytest.raises(ApiException) as refused:
        handovers.give(backend, config, uuid, confined=True)
    assert (refused.value.status, refused.value.code) == (403, "path.not_allowed")

    ref = backend.state.vm(uuid).disks[0]
    backend.state.vm(uuid).disks[0] = dataclasses.replace(ref, path=str(outside), format="raw")
    with pytest.raises(ApiException) as refused:
        handovers.give(backend, config, uuid, confined=True)
    assert refused.value.code == "path.not_allowed"
    # The owner may.
    handovers.close(handovers.give(backend, config, uuid).id)
    assert two.nothing_left()


def test_a_disk_never_fills_the_computer(two: Two, monkeypatch: pytest.MonkeyPatch) -> None:
    uuid, _raw = two.fill(two.there, "Web")
    monkeypatch.setattr("kvmstudio.services.handover.KEEP_FREE", 10**18)
    task = two.copy("download", uuid)
    assert (task["state"], task["error_code"]) == ("failed", "handover.no_space")
    assert two.nothing_left()


def test_pieces_only_go_at_their_place(two: Two) -> None:
    http = two.there.http
    id_ = http.post("/api/handover/in", json={"vm": VM, "name": "b"}).json()["id"]
    base = f"/api/handover/in/{id_}"
    assert http.put(f"{base}/disks/0?offset=0", content=b"abc").status_code == 204
    again = http.put(f"{base}/disks/0?offset=0", content=b"abc")
    assert (code(again), again.json()["error"]["detail"]) == ("handover.wrong_place", "3")
    assert http.get(base).json()["held"] == [3]
    assert code(http.put(f"{base}/disks/7?offset=0", content=b"x")) == "handover.not_found"
    assert code(http.post(f"{base}/finish", json={"digests": []})) == "handover.incomplete"
    assert _finish(two.there, base, "0" * 64)["error_code"] == "import.damaged"
    assert code(http.get(base)) == "handover.not_found"
    assert two.nothing_left()


def test_more_than_the_disk_holds_is_refused(two: Two, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("kvmstudio.services.handover.SPARE", 0)
    http, small = two.there.http, {**VM, "disks": [{"bus": "virtio", "size": 100}]}
    id_ = http.post("/api/handover/in", json={"vm": small, "name": "b"}).json()["id"]
    sent = http.put(f"/api/handover/in/{id_}/disks/0?offset=0", content=b"x" * 200)
    assert code(sent) == "handover.too_large"


def test_a_copy_nobody_asks_for_any_more_is_forgotten(two: Two) -> None:
    now = [0.0]
    uuid, _raw = two.fill(two.there, "Web")
    config = two.there.http.app.state.context.config  # type: ignore[attr-defined]
    handovers = Handovers(clock=lambda: now[0])
    found = handovers.give(two.there.backend, config, uuid)
    now[0] = IDLE_S - 1
    handovers.purge()
    assert handovers.get(found.id) is found  # which makes it last
    now[0] = 2 * IDLE_S
    handovers.purge()
    assert not found.folder.exists()
    with pytest.raises(ApiException, match="over"):
        handovers.get(found.id)


def _templates(lab: Lab) -> list[str]:
    vms = lab.backend.state.vms.values()
    return [vm.name for vm in vms if vm.metadata.get("template") == "yes"]


def test_a_template_stays_one_both_ways(two: Two) -> None:
    uuid, _raw = two.fill(two.there, "Base")
    two.there.backend.vms.set_template(uuid, True)
    task = two.copy("download", uuid)
    assert task["state"] == "done", task
    made = task["result"]["uuid"]
    assert two.here.backend.state.vm(made).metadata["template"] == "yes"
    task = two.copy("upload", made, name="Retour")
    assert task["result"]["warnings"] == []
    assert _templates(two.there) == ["Base", "Retour"]


def test_an_older_one_is_asked_for_a_template(two: Two, monkeypatch: pytest.MonkeyPatch) -> None:
    uuid, _raw = two.fill(two.here, "Base")
    two.here.backend.vms.set_template(uuid, True)
    real = Link.request

    def older(self: Link, method: str, path: str, body: bytes | None = None, **kind: Any) -> Any:
        if path == "/api/handover/in" and body:
            asked = json.loads(body)
            del asked["vm"]["template"]
            body = json.dumps(asked).encode()
        return real(self, method, path, body, **kind)

    monkeypatch.setattr(Link, "request", older)
    task = two.copy("upload", uuid)
    assert task["result"]["warnings"] == []
    assert _templates(two.there) == ["Copie"]
