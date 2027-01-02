"""A vCenter server: each of its hosts seen as an ESXi server.

Tried by hand against vcsim, the simulator of govmomi; here, against a few
answers written down.
"""

from __future__ import annotations

import ssl
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from kvmstudio.errors import ApiException
from kvmstudio.esxi import access, files, ssh_disk, vms
from kvmstudio.esxi.client import HOST, EsxiClient, Ref, el, ref, text
from kvmstudio.esxi.layers import _readable
from kvmstudio.esxi.servers import EsxiServers
from kvmstudio.esxi.vcenter import Place, VcenterClient
from kvmstudio.pve.servers import Server as Known

ROOT: Ref = ("Folder", "group-d1")


class Server:
    """Two hosts, with a VM each."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, Ref, list[Ref]]] = []

    def send(
        self, _client: EsxiClient, method: str, target: Ref, args: tuple[ET.Element | None, ...]
    ) -> ET.Element:
        named = [
            (n.get("type", ""), n.text or "")
            for a in args
            if a is not None
            for n in a.iter()
            if n.get("type")
        ]
        self.asked.append((method, target, named))
        answer = el("Answer")
        if method == "RetrievePropertiesEx":
            host = next(name for kind, name in named if kind == "HostSystem")
            vm = {"host-1": "vm-41", "host-2": "vm-42"}[host]
            config = el("val", el("name", f"on {host}"), el("numCpu", 2), el("memorySizeMB", 512))
            state = el("val", "poweredOff")
            answer.append(
                el(
                    "returnval",
                    el(
                        "objects",
                        ref("obj", ("VirtualMachine", vm)),
                        el("propSet", el("name", "summary.config"), config),
                        el("propSet", el("name", "runtime.powerState"), state),
                    ),
                )
            )
        return answer


def _place(number: int) -> Place:
    return Place(
        f"esx{number}",
        ("HostSystem", f"host-{number}"),
        ("ResourcePool", f"resgroup-{number}"),
        ("Datacenter", "datacenter-3"),
        "Lab/Paris",
        ("Folder", "group-v4"),
    )


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Server:
    made = Server()
    monkeypatch.setattr(
        EsxiClient,
        "_send",
        lambda self, method, target, args, timeout=20: made.send(self, method, target, args),
    )
    return made


@pytest.fixture
def client(server: Server) -> VcenterClient:
    made = VcenterClient("vc", 443, "admin", "x", None)
    made._shared.content = {
        "rootFolder": ROOT,
        "propertyCollector": ("PropertyCollector", "propertyCollector"),
        "fileManager": ("FileManager", "FileManager"),
        "virtualDiskManager": ("VirtualDiskManager", "virtualDiskManager"),
    }
    made._shared.places, made._shared.read = [_place(1), _place(2)], time.monotonic()
    return made


def test_the_vms_of_every_host_are_listed(client: VcenterClient) -> None:
    found = vms.list_vms(client)
    assert [(v.vmid, v.node, v.movable) for v in found] == [(41, "esx1", True), (42, "esx2", True)]


def test_the_names_of_a_host_become_those_of_the_server(
    client: VcenterClient, server: Server
) -> None:
    there = client.on("esx2")
    there.call("X", HOST, ref("vm", ("VirtualMachine", "42")), *there.beside())
    assert server.asked[-1] == (
        "X",
        ("HostSystem", "host-2"),
        [("VirtualMachine", "vm-42"), ("ResourcePool", "resgroup-2"), ("HostSystem", "host-2")],
    )
    there.call("Y", ("FileManager", "ha-nfc-file-manager"))
    assert server.asked[-1][1] == ("FileManager", "FileManager")
    # What an ESXi server has, and this one has not.
    with pytest.raises(ApiException) as refused:
        there.call("Z", ("HostLocalAccountManager", "ha-localacctmgr"))
    assert refused.value.code == "esxi.not_on_vcenter"
    with pytest.raises(ApiException):
        client.on("elsewhere")


def test_files_are_asked_in_the_datacenter_of_the_host(client: VcenterClient) -> None:
    conn, where = client.on("esx1")._way("/folder/a.iso?dcPath=ha-datacenter&dsName=ds", 5)
    conn.close()
    assert where == "/folder/a.iso?dcPath=Lab%2FParis&dsName=ds"


def test_disks_are_copied_and_moved_in_the_datacenter_of_the_host(
    client: VcenterClient, server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A real vCenter server 9 refuses "[datastore] path" alone: "dcPath".
    there = client.on("esx1")
    monkeypatch.setattr(type(there), "run", lambda self, *a, **_k: self.call(*a))
    files.copy_disk(there, "[ds] a.vmdk", "[ds] b.vmdk", lambda _p: None)
    files.move_disk(there, "[ds] b.vmdk", "[ds] c.vmdk")
    assert [(m, named) for m, _, named in server.asked[-2:]] == [
        ("CopyVirtualDisk_Task", [("Datacenter", "datacenter-3")] * 2),
        ("MoveVirtualDisk_Task", [("Datacenter", "datacenter-3")] * 2),
    ]


def test_a_host_shows_the_certificate_the_server_tells(
    client: VcenterClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kvmstudio.tls import ensure_certificate

    cert, _key = ensure_certificate(["127.0.0.1"], tmp_path)
    shown = cert.read_text()
    monkeypatch.setattr(ssl, "get_server_certificate", lambda *_a, **_k: shown)
    with pytest.raises(ApiException) as refused:
        client.tls_of("esx1", 443)  # nobody said what it is
    assert refused.value.code == "pve.certificate_changed"
    client.trust("esx1:443", "AA:BB")
    with pytest.raises(ApiException):
        client.tls_of("esx1", 443)
    import hashlib

    print_ = hashlib.sha256(ssl.PEM_cert_to_DER_cert(shown)).hexdigest().upper()
    client.trust("esx1:443", ":".join(print_[i : i + 2] for i in range(0, 64, 2)))
    assert client.tls_of("esx1", 443).verify_mode == ssl.CERT_REQUIRED


# An ESXi server alone


class Alone(EsxiClient):
    def __init__(self, running: bool = False) -> None:
        super().__init__("esx", 443, "admin", "x", None)
        self.running = running
        self.called: list[str] = []

    def value(self, target: Ref, path: str) -> ET.Element:
        if path == "configManager.serviceSystem":
            return el("val", "service")
        return el("val", el("row", el("key", "TSM-SSH"), el("running", self.running)))

    def call(
        self, method: str, target: Ref, *args: ET.Element | None, timeout: float = 20
    ) -> ET.Element:
        self.called.append(method)
        self.running = {"StartService": True, "StopService": False}.get(method, self.running)
        return el("Answer")


def test_ssh_is_turned_off_after_the_last_copy_and_only_if_it_was_off() -> None:
    client = Alone()
    with ssh_disk.turned_on(client):
        with ssh_disk.turned_on(client):
            assert client.running
        assert client.running  # another copy goes on
    assert client.called == ["StartService", "StopService"]
    client = Alone(running=True)
    with ssh_disk.turned_on(client):
        pass
    assert client.called == []


def test_ssh_is_turned_on_again_on_a_server_that_restarted() -> None:
    client, tries = Alone(), []

    def start(more: list[str], script: str, terminal: int | None = None) -> subprocess.Popen[bytes]:
        tries.append(client.running)
        # Says the size of the file, as the server does, once SSH answers.
        says = "import sys; sys.stdout.buffer.write(bytes(7) + b'x'); sys.stdout.flush()"
        fails = "import sys; sys.exit(255)"
        pipe = subprocess.PIPE
        program = [sys.executable, "-c", says if client.running else fails]
        return subprocess.Popen(program, stdin=pipe, stdout=pipe, stderr=pipe)  # noqa: S603

    with ssh_disk.turned_on(client):
        client.running = False
        disk = ssh_disk.opened(client, start, "[store] a/a-flat.vmdk")
        assert (disk.size, tries) == (ord("x"), [False, True])
        disk.close()
    assert client.called == ["StartService", "StartService", "StopService"]
    # Nobody copies: what the administrator turned off stays so.
    ssh_disk._on_again(client)
    assert not client.running


@pytest.mark.parametrize("user", ["root", "vpxuser", "admin", "a b", "x;reboot", "-x", ""])
def test_the_accounts_of_the_server_stay_as_they_are(user: str) -> None:
    client = Alone()
    with pytest.raises(ApiException):
        access.delete_user(client, user)
    with pytest.raises(ApiException):
        access.create_user(client, user, "secret", "")
    assert client.called == []


def test_only_a_known_sector_size_is_wiped_from_a_delta(tmp_path: Path) -> None:
    for value, left in ((512, 0), (4096, 4096)):
        delta = tmp_path / f"{value}.vmdk"
        delta.write_bytes(bytes(48) + value.to_bytes(8, "little") + b"rest")
        _readable(delta)
        raw = delta.read_bytes()
        assert (int.from_bytes(raw[48:56], "little"), raw[56:]) == (left, b"rest")
    assert text(None, "x") == ""


def test_its_hosts_are_remembered(client: VcenterClient) -> None:
    kept = EsxiServers()._kept(Known(id="esxi-1", host="vc", username="admin"), client)
    assert (kept.vcenter, list(kept.members)) == (True, ["esx1", "esx2"])
