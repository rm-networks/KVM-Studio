"""The servers of a Proxmox Datacenter Manager, with the paths of Proxmox VE."""

from __future__ import annotations

from typing import Any

import pytest

from kvmstudio.errors import ApiException
from kvmstudio.pve import pdm, vms
from kvmstudio.pve.servers import Server
from kvmstudio.services.tasks import Task

UPID = "UPID:pve:0001:0002:0003:qmstart:100:root@pam:"


class Manager(pdm.PdmClient):
    """Answers without a network."""

    def __init__(self, answers: dict[str, Any]) -> None:
        super().__init__("pdm", 8443, "root@pam", "x", None)
        self.answers = answers
        self.asked: list[tuple[str, str, dict[str, Any]]] = []

    def _signed_call(self, method: str, path: str, params: Any) -> dict[str, Any]:
        self.asked.append((method, path, dict(params)))
        return {"data": self.answers.get(path)}


BASE = "/pve/remotes/paris"


@pytest.fixture
def manager() -> Manager:
    row = {"vmid": 100, "name": "web", "status": "running", "cpus": 2.0, "maxmem": 2**30}
    return Manager(
        {
            "/remotes/remote": [{"id": "paris", "type": "pve"}, {"id": "nas", "type": "pbs"},
                                {"id": "lyon", "type": "pve", "nodes": [
                                    "[2001:db8::1]:8006", "hostname=lyon2.lan,fingerprint=a:b"]}],
            f"{BASE}/nodes": [{"node": "pve", "status": "online"}],
            f"{BASE}/qemu": [row, {**row, "vmid": 101, "name": "model", "status": "stopped"}],
            f"{BASE}/resources": [{"vmid": 101, "template": True}],
            f"{BASE}/qemu/100/start": f"pve:paris!{UPID}",
            f"{BASE}/qemu/100/config": {"onboot": False, "agent": True},
            "/pve/remotes/lyon/cluster-nextid": 103,
        }
    )  # fmt: skip


def test_only_its_proxmox_ve_servers_are_listed(manager: Manager) -> None:
    assert manager.remotes() == {"lyon": ["2001:db8::1", "lyon2.lan"], "paris": []}


def test_the_vms_of_a_server(manager: Manager) -> None:
    found = vms.list_vms(manager.on("paris"))
    assert [(v.vmid, v.state, v.template) for v in found] == [
        (100, "running", False),
        (101, "shutoff", True),
    ]


def test_calls_take_the_paths_of_the_manager(manager: Manager) -> None:
    server = manager.on("paris")
    # A task has the name a server gives it: it is followed as any other.
    assert server.post("/nodes/pve/qemu/100/status/start") == UPID
    assert manager.asked[-1] == ("POST", f"{BASE}/qemu/100/start", {"node": "pve"})
    assert server.get("/nodes/pve/qemu/100/config") == {"onboot": 0, "agent": 1}
    server.get(f"/nodes/pve/tasks/{UPID}/status")
    assert manager.asked[-1][1].startswith(f"{BASE}/tasks/pve%3Aparis%21UPID%3Apve%3A")
    assert server.screen("/nodes/pve/qemu/100/vncwebsocket?port=0&vncticket=a%2Fb") == (
        f"{BASE}/qemu/100/vncwebsocket?port=0&vncticket=a%2Fb"
    )


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("DELETE", "/nodes/pve/qemu/100"),
        ("POST", "/nodes/pve/qemu"),
        ("GET", "/nodes/pve/storage/local/content"),
        ("GET", "/access/users"),
        ("PUT", "/nodes/pve/qemu/100/resize"),
        ("GET", "/nodes/pve/qemu/100/../../../../access/users"),
    ],
)
def test_what_it_does_not_hand_on_is_refused(manager: Manager, method: str, path: str) -> None:
    with pytest.raises(ApiException) as refused:
        manager.on("paris")._signed_call(method, path, {})
    assert refused.value.code == "pdm.not_offered"
    assert manager.asked == []


def test_a_name_stays_a_name(manager: Manager) -> None:
    with pytest.raises(ApiException):
        manager.on("../../access")


def test_a_vm_moves_to_another_of_its_servers(
    manager: Manager, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("kvmstudio.pve.node.follow", lambda *_a: None)
    task = Task("t", "pve_migrate")
    made = pdm.move(
        manager.on("paris"),
        100,
        manager.on("lyon"),
        task,
        storage="fast",
        bridge="vmbr0",
        keep=False,
    )
    assert made == {"vmid": 103, "name": "web"}
    method, path, form = manager.asked[-1]
    assert (method, path) == ("POST", f"{BASE}/qemu/100/remote-migrate")
    assert (form["target"], form["target-vmid"], form["online"], form["delete"]) == (
        "lyon", 103, 1, 1,
    )  # fmt: skip
    with pytest.raises(ApiException) as refused:
        pdm.move(
            manager.on("paris"),
            100,
            Manager({}).on("lyon"),
            task,
            storage="a",
            bridge="b",
            keep=True,
        )
    assert refused.value.code == "pdm.not_together"


def test_its_servers_stay_in_the_list_without_it(
    manager: Manager, monkeypatch: pytest.MonkeyPatch
) -> None:
    servers = pdm.PdmServers()
    servers._save([Server(id="pdm-1", host="pdm.lan", username="root@pam")])
    assert list(servers.remotes()) == []
    servers._sessions["pdm-1"] = manager
    there = [("pdm-1", "lyon", ["2001:db8::1", "lyon2.lan"]), ("pdm-1", "paris", [])]
    assert list(servers.remotes()) == there

    def silent() -> None:
        raise ApiException(503, "pve.unreachable", "pdm.lan")

    monkeypatch.setattr(manager, "remotes", silent)
    assert list(servers.remotes()) == there
    servers.disconnect("pdm-1")
    assert list(pdm.PdmServers().remotes()) == there  # after a restart too
