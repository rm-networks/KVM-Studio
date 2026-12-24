"""Pools, users and permissions of a Proxmox VE server."""

from __future__ import annotations

import pytest

from .answers import code
from .fake_pve import FakePve
from .test_pve import Studio, certificate, pve, studio

__all__ = ["certificate", "pve", "studio"]  # the fixtures of the fake server


def test_who_may_do_what_is_shown(studio: Studio, pve: FakePve) -> None:
    pve.vms[100] = {"name": "web"}
    shown = studio.http.get(f"{studio.connect()}/access").json()
    assert shown["pools"] == [{"id": "lab", "comment": ""}]
    assert {m["pool"] for m in shown["members"]} == {"lab"}
    assert [(u["id"], u["enabled"]) for u in shown["users"]] == [
        ("lea@pve", False),
        ("root@pam", True),
    ]
    assert shown["permissions"] == [
        {"path": "/pool/lab", "kind": "user", "who": "lea@pve", "role": "PVEVMUser",
         "propagate": True}
    ]  # fmt: skip


def test_pools_users_and_roles_are_changed(studio: Studio, pve: FakePve) -> None:
    http, base = studio.http, f"{studio.connect()}/access"
    assert http.post(f"{base}/pools", json={"id": "tp/a", "comment": "x"}).status_code == 204
    assert http.put(f"{base}/pools", json={"pool": "tp/a", "vmid": 100, "member": True}).is_success
    assert http.put(f"{base}/pools", json={"pool": "lab", "vmid": 100, "member": False}).is_success
    assert pve.called("PUT", "/pools") == [
        {"poolid": "tp/a", "vms": "100", "allow-move": "1"},
        {"poolid": "lab", "vms": "100", "delete": "1"},
    ]
    assert http.delete(f"{base}/pools", params={"pool": "tp/a"}).status_code == 204

    user = {"name": "max", "password": "un mot de passe", "comment": ""}
    assert http.post(f"{base}/users", json=user).status_code == 204
    assert pve.called("POST", "/access/users")[0]["userid"] == "max@pve"
    assert http.put(f"{base}/users/max@pve", json={"enabled": False}).status_code == 204
    assert http.delete(f"{base}/users/max@pve").status_code == 204
    role = {"path": "/pool/lab", "kind": "user", "who": "max@pve", "role": "PVEVMUser"}
    assert http.put(f"{base}/permissions", json={**role, "given": True}).status_code == 204
    assert http.put(f"{base}/permissions", json={**role, "given": False}).status_code == 204
    given, withdrawn = pve.called("PUT", "/access/acl")
    assert given["users"] == "max@pve"
    assert "delete" not in given
    assert withdrawn["delete"] == "1"


@pytest.mark.parametrize("user", ["root@pam", "a b@pve", "../x"])
def test_root_and_odd_names_are_refused(studio: Studio, pve: FakePve, user: str) -> None:
    base = f"{studio.connect()}/access"
    answer = studio.http.delete(f"{base}/users/{user}")
    assert answer.status_code in (400, 404, 405, 409)
    assert not pve.called("DELETE", f"/access/users/{user}")
    role = {"path": "/a/../b c", "kind": "user", "who": "max@pve", "role": "X", "given": True}
    assert code(studio.http.put(f"{base}/permissions", json=role)) == "pve.bad_id"
