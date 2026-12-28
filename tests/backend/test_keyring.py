"""The password of a server, kept by the system when the person asks for it."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from kvmstudio.errors import ApiException
from kvmstudio.services import keyring

from .answers import code
from .fake_pve import PASSWORD, FakePve
from .test_pve import Studio, certificate, pve, studio

__all__ = ["certificate", "pve", "studio"]  # the fixtures of the fake server

TOOL = """#!/usr/bin/env python3
import json, os, sys
path = os.environ["FAKE_KEYRING"]
held = json.load(open(path)) if os.path.exists(path) else {}
verb, key = sys.argv[1], sys.argv[-1]
if os.environ.get("KEYRING_LOCKED"):
    sys.exit("the keyring is locked")
if verb == "store":
    held[key] = sys.stdin.read()
elif verb == "lookup":
    if key not in held:
        sys.exit(1)
    sys.stdout.write(held[key])
else:
    held.pop(key, None)
json.dump(held, open(path, "w"))
open(path + ".args", "a").write(" ".join(sys.argv) + "\\n")
"""


@pytest.fixture
def held(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A keyring of our own: never the one of the person running the tests."""
    if sys.platform == "win32":
        pytest.skip("secret-tool")
    tool = tmp_path / "bin" / "secret-tool"
    tool.parent.mkdir()
    tool.write_text(TOOL)
    tool.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tool.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_KEYRING", str(tmp_path / "keyring.json"))
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/none")
    return tmp_path / "keyring.json"


def test_a_password_is_kept_used_then_forgotten(studio: Studio, pve: FakePve, held: Path) -> None:
    http = studio.http
    assert http.get("/api/keyring").json() == {"available": True}
    studio.connect()
    (server,) = http.get("/api/pve/servers").json()
    assert server["saved"] is False
    body = {"host": server["host"], "port": server["port"], "username": server["username"]}
    # Nothing is kept unless asked for.
    assert code(http.post("/api/pve/servers", json=body)) == "keyring.nothing"
    given = {**body, "password": PASSWORD, "remember": True}
    assert http.post("/api/pve/servers", json=given).json()["saved"] is True
    assert json.loads(held.read_text()) == {server["id"]: PASSWORD}
    # In the keyring only: neither in our files, nor on a command line.
    assert PASSWORD not in Path(f"{held}.args").read_text()
    http.post(f"/api/pve/servers/{server['id']}/disconnect")
    again = http.post("/api/pve/servers", json=body)
    assert again.json()["connected"] is True
    # It only serves the server it was given for.
    other = {**body, "username": "autre@pam"}
    assert code(http.post("/api/pve/servers", json=other)) == "keyring.nothing"

    assert http.post("/api/pve/servers", json={**given, "remember": False}).json()["saved"] is False
    assert json.loads(held.read_text()) == {}
    http.post("/api/pve/servers", json=given)
    http.delete(f"/api/pve/servers/{server['id']}")
    assert json.loads(held.read_text()) == {}


def test_a_locked_keyring_does_not_keep_from_connecting(
    studio: Studio, pve: FakePve, held: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    studio.connect()
    (server,) = studio.http.get("/api/pve/servers").json()
    monkeypatch.setenv("KEYRING_LOCKED", "1")
    body = {"host": server["host"], "port": server["port"], "username": server["username"],
            "password": PASSWORD, "remember": True}  # fmt: skip
    answer = studio.http.post("/api/pve/servers", json=body).json()
    assert (answer["connected"], answer["saved"]) == (True, False)
    with pytest.raises(ApiException, match="locked"):
        keyring.read("x")


def test_another_account_takes_the_place_of_the_one_of_a_server(
    studio: Studio, pve: FakePve, held: Path
) -> None:
    http = studio.http
    studio.connect()
    (server,) = http.get("/api/pve/servers").json()
    body = {"host": server["host"], "port": server["port"], "server": server["id"]}
    root = {**body, "username": server["username"], "password": PASSWORD, "remember": True}
    assert http.post("/api/pve/servers", json=root).json()["saved"] is True
    http.post(f"/api/pve/servers/{server['id']}/disconnect")

    # The password kept is not the one of this account.
    other = {**body, "username": "autre@pam"}
    assert code(http.post("/api/pve/servers", json=other)) == "keyring.nothing"
    answer = http.post("/api/pve/servers", json={**other, "password": PASSWORD}).json()
    assert (answer["id"], answer["username"]) == (server["id"], "autre@pam")
    assert [s["username"] for s in http.get("/api/pve/servers").json()] == ["autre@pam"]
    # Not asked to be kept: the one before does not stay under its name.
    assert answer["saved"] is False
    assert json.loads(held.read_text()) == {}

    studio.connect()  # root again, as another line of the list
    taken = {**root, "server": server["id"]}
    assert code(http.post("/api/pve/servers", json=taken)) == "pve.already_listed"
