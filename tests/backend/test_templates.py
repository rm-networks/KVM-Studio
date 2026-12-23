"""Templates: conversion, what they refuse, and the clones made from them."""

from __future__ import annotations

import stat
from pathlib import Path
from typing import Any

import libvirt
import pytest
from fastapi.testclient import TestClient

from kvmstudio.backend.linux.connection import LibvirtConnection
from kvmstudio.backend.linux.metadata import metadata_values
from kvmstudio.backend.linux.vms import Vms

from .helpers import AUTH
from .test_clone import clone_request, pytestmark, source  # noqa: F401


def convert(client: TestClient, uuid: str, on: bool = True) -> Any:
    return client.put(f"/api/vms/{uuid}/template", headers=AUTH, json={"template": on})


def entry(client: TestClient, uuid: str) -> dict[str, Any]:
    vms: list[dict[str, Any]] = client.get("/api/vms", headers=AUTH).json()
    return next(v for v in vms if v["uuid"] == uuid)


def writable(path: Path) -> bool:
    return bool(stat.S_IMODE(path.stat().st_mode) & 0o222)


def test_a_template_only_makes_clones(
    lib_client: TestClient,
    conn: LibvirtConnection,
    source: str,  # noqa: F811
    library: Path,
) -> None:
    disk = library / "src-vm" / "src-vm.qcow2"
    assert not entry(lib_client, source)["template"]
    assert convert(lib_client, source).status_code == 204
    assert entry(lib_client, source)["template"]
    assert not writable(disk)

    path = f"/api/vms/{source}"
    refused = [
        lib_client.post(f"{path}/power/start?force=true", headers=AUTH),
        lib_client.post(f"{path}/disks/vda/expand", headers=AUTH, json={"gib": 2}),
        lib_client.post(f"{path}/disks", headers=AUTH, json={"size_gib": 1}),
        lib_client.delete(f"{path}/disks/vda?delete_file=true", headers=AUTH),
        lib_client.post(
            f"{path}/snapshots",
            headers=AUTH,
            json={"name": "s", "description": "", "memory": False},
        ),
    ]
    assert [(r.status_code, r.json()["error"]["code"]) for r in refused] == [
        (409, "template.read_only")
    ] * 5

    for kind, name in (("full", "copy"), ("linked", "linked")):
        done = clone_request(lib_client, source, kind=kind, name=name)
        assert done["state"] == "done", done
        xml = conn.run(lambda c, n=name: c.lookupByName(n).XMLDesc(0))  # type: ignore[misc]
        assert "template" not in metadata_values(xml)
        assert writable(library / name / f"{name}.qcow2")
        assert (
            lib_client.post(
                f"/api/vms/{done['result']['uuid']}/power/start", headers=AUTH
            ).status_code
            == 204
        )

    # A linked clone reads its disks: it stays, whole or not, and stays a template.
    for response in (
        lib_client.delete(f"{path}?files=true", headers=AUTH),
        lib_client.delete(path, headers=AUTH),
        convert(lib_client, source, False),
    ):
        assert response.json()["error"]["code"] == "vm.has_linked_clones"
    assert disk.is_file()


def test_back_to_a_vm(lib_client: TestClient, source: str, library: Path) -> None:  # noqa: F811
    convert(lib_client, source)
    assert convert(lib_client, source, False).status_code == 204
    assert not entry(lib_client, source)["template"]
    assert writable(library / "src-vm" / "src-vm.qcow2")
    assert lib_client.post(f"/api/vms/{source}/power/start", headers=AUTH).status_code == 204


@pytest.mark.parametrize("files", [True, False])
def test_removing_a_template(
    lib_client: TestClient,
    conn: LibvirtConnection,
    source: str,  # noqa: F811
    library: Path,
    monkeypatch: pytest.MonkeyPatch,
    files: bool,
) -> None:
    def undefine(self: Vms, uuid: str, *, delete_nvram: bool) -> None:
        # The test driver knows none of the flags of undefineFlags().
        conn.run(lambda c: c.lookupByUUIDString(uuid).undefine())

    monkeypatch.setattr(Vms, "undefine", undefine)
    convert(lib_client, source)
    disk = library / "src-vm" / "src-vm.qcow2"
    assert lib_client.delete(f"/api/vms/{source}?files={files}", headers=AUTH).status_code == 200
    # Left on disk, it can be given to another VM.
    assert not disk.exists() if files else writable(disk)


def test_only_a_stopped_vm_without_snapshots(
    lib_client: TestClient,
    conn: LibvirtConnection,
    source: str,  # noqa: F811
) -> None:
    lib_client.post(f"/api/vms/{source}/power/start", headers=AUTH)
    assert convert(lib_client, source).json()["error"]["code"] == "vm.not_shut_off"
    lib_client.post(f"/api/vms/{source}/power/poweroff", headers=AUTH)

    def snapshot(c: libvirt.virConnect) -> None:
        c.lookupByUUIDString(source).snapshotCreateXML("<domainsnapshot/>", 0)

    conn.run(snapshot)
    assert convert(lib_client, source).json()["error"]["code"] == "template.has_snapshots"
    assert not entry(lib_client, source)["template"]
    conn.run(lambda c: c.lookupByUUIDString(source).snapshotCurrent(0).delete(0))
