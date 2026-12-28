"""Backups, jobs and disks moved on a Proxmox VE server (fake_pve)."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import pytest

from .answers import code
from .fake_pve import UPID, FakePve
from .test_pve import Studio, certificate, pve, studio  # noqa: F401 (fixtures)

NODE = "/nodes/pve"
HELD = "local:backup/vzdump-qemu-100-2026_12_01-02_00_00.vma.zst"
JOB = "639ca439-6646-4ca7-b63c-d73f7c022eca"


@pytest.fixture
def held(studio: Studio, pve: FakePve, monkeypatch: pytest.MonkeyPatch) -> str:  # noqa: F811
    """A server that takes backups, and holds one of a VM that is off."""
    pve.add(100, scsi0="local:vm-100-disk-0,size=8G")
    pve.content = "images,backup"
    jobs: dict[str, dict[str, Any]] = {
        JOB: {
            "id": JOB,
            "schedule": "02:00",
            "storage": "local",
            "vmid": "100,200",
            "enabled": 1,
            "next-run": 9,
            "prune-backups": {"keep-last": "2"},
        }
    }
    known = pve.answer

    def answer(method: str, path: str, form: dict[str, str]) -> tuple[int, Any]:
        if form.get("content") == "backup":
            container = "local:backup/vzdump-lxc-9.tar.zst"
            rows = [
                {"volid": HELD, "vmid": 100, "ctime": 5, "size": 7, "notes": "ok"},
                {"volid": container, "vmid": 9, "ctime": 8},
            ]
            return 200, rows
        if path == "/cluster/backup":
            return 200, list(jobs.values()) if method == "GET" else None
        if path.startswith("/cluster/backup/"):
            if method == "DELETE":
                jobs.clear()
            return 200, jobs.get(path.rpartition("/")[2])
        if path == f"{NODE}/vzdump" or path.endswith("/move_disk"):
            return 200, UPID
        return known(method, path, form)

    monkeypatch.setattr(pve, "answer", answer)
    return studio.connect()


def test_backups_are_listed_the_latest_first(studio: Studio, held: str) -> None:  # noqa: F811
    found = studio.http.get(f"{held}{NODE}/backups").json()
    assert [(b["vmid"], b["vm"]) for b in found["backups"]] == [(9, False), (100, True)]
    assert found["storages"] == ["local"]
    assert (found["jobs"][0]["vmids"], found["jobs"][0]["next"]) == ([100, 200], 9)


def test_a_vm_is_backed_up(studio: Studio, pve: FakePve, held: str) -> None:  # noqa: F811
    body = {"storage": "local", "mode": "snapshot", "notes": "before {{x}}\nthe update"}
    assert studio.http.post(f"{held}/vms/100/backup", json=body).status_code == 202
    [asked] = pve.called("POST", f"{NODE}/vzdump")
    # The server would replace what is between two braces.
    assert asked["notes-template"] == "before { {x} }\\nthe update"
    assert (asked["vmid"], asked["mode"], asked["storage"]) == ("100", "snapshot", "local")


def test_a_backup_is_restored(studio: Studio, pve: FakePve, held: str) -> None:  # noqa: F811
    url = f"{held}{NODE}/restore"
    body: dict[str, Any] = {"volume": HELD, "storage": "local", "over": None}
    assert studio.http.post(url, json=body).status_code == 202
    [made] = pve.called("POST", f"{NODE}/qemu")
    assert (made["vmid"], made["unique"], made["archive"]) == ("101", "1", HELD)
    assert "force" not in made
    pve.status[100] = "running"
    assert code(studio.http.post(url, json={**body, "over": 100})) == "vm.not_shut_off"
    for volume in ("local:iso/a.iso", "local:backup/../../etc/passwd", "/etc/passwd"):
        assert code(studio.http.post(url, json={**body, "volume": volume})) == "pve.bad_id"
    assert len(pve.called("POST", f"{NODE}/qemu")) == 1


def test_only_backups_are_deleted_there(studio: Studio, pve: FakePve, held: str) -> None:  # noqa: F811
    pve.uploads[HELD] = b""
    url = f"{held}{NODE}/backups"
    assert studio.http.delete(url, params={"volume": HELD}).status_code == 204
    assert HELD not in pve.uploads
    assert code(studio.http.delete(url, params={"volume": "local:100/disk.qcow2"})) == "pve.bad_id"
    assert len(pve.called("DELETE", ".*")) == 1


def test_a_job_is_made_run_and_deleted(studio: Studio, pve: FakePve, held: str) -> None:  # noqa: F811
    jobs = f"{held}/backup-jobs"
    new = {"schedule": "sat 03:30", "storage": "local", "mode": "stop", "vmids": None, "keep": 3}
    assert studio.http.post(jobs, json=new).status_code == 204
    [made] = pve.called("POST", "/cluster/backup")
    assert (made["all"], made["prune-backups"]) == ("1", "keep-last=3")
    assert code(studio.http.post(jobs, json={**new, "schedule": "02:00\nx"})) == "pve.bad_id"

    assert studio.http.post(f"{jobs}/{JOB}/run").status_code == 202
    [run] = pve.called("POST", f"{NODE}/vzdump")
    # Only the VM this server has, and nothing of when the job runs.
    assert run == {"storage": "local", "vmid": "100", "prune-backups": "keep-last=2"}
    assert code(studio.http.delete(f"{jobs}/{quote('a b')}")) == "pve.bad_id"
    assert studio.http.delete(f"{jobs}/{JOB}").status_code == 204
    assert studio.http.get(f"{held}{NODE}/backups").json()["jobs"] == []


def test_a_disk_moves_to_another_storage(studio: Studio, pve: FakePve, held: str) -> None:  # noqa: F811
    url = f"{held}/vms/100/disks/scsi0/move"
    body = {"digest": "d1", "storage": "fast", "format": "qcow2"}
    assert studio.http.post(url, json=body).status_code == 202
    [asked] = pve.called("POST", ".*/move_disk")
    assert (asked["disk"], asked["storage"], asked["format"]) == ("scsi0", "fast", "qcow2")
    assert asked["delete"] == "1"
    pve.vms[100]["parent"] = "before"
    assert code(studio.http.post(url, json=body)) == "pve.moved_with_snapshots"
