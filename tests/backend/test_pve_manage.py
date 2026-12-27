"""Managing a Proxmox VE server and the hardware of its VMs (fake_pve)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

from kvmstudio.pve import console, hardware
from kvmstudio.pve import vms as remote

from .answers import code
from .fake_pve import FakePve
from .test_pve import Studio, certificate, pve, studio  # noqa: F401 (fixtures)

NODE = "/nodes/pve"


def test_the_page_of_a_server(studio: Studio, pve: FakePve) -> None:  # noqa: F811
    base = studio.connect()
    shown = studio.http.get(f"{base}{NODE}/usage").json()
    assert (shown["version"], shown["cpus"], shown["cpu_percent"]) == ("9.1.2", 8, 25.0)
    assert [s["name"] for s in shown["storages"]] == ["local"]


def test_the_lists_of_a_server_keep_their_order(studio: Studio, pve: FakePve) -> None:  # noqa: F811
    base = studio.connect()
    pve.more_storages = ["zfs", "Backup", "nas"]
    pve.tasks = [
        {"upid": f"UPID:pve:{key}:", "starttime": start, "endtime": 10}
        for key, start in (("b", 5), ("c", 9), ("a", 5))
    ]
    for _ in range(3):
        used = studio.http.get(f"{base}{NODE}/usage").json()["storages"]
        offered = studio.http.get(f"{base}{NODE}").json()["storages"]
        for shown in (used, offered):
            assert [s["name"] for s in shown] == ["Backup", "local", "nas", "zfs"]
        pve.tasks.reverse()
        tasks = studio.http.get(f"{base}{NODE}/tasks").json()
        assert [t["id"] for t in tasks] == [f"UPID:pve:{key}:" for key in "cab"]


def test_tasks_that_run_come_first_with_their_progress(studio: Studio, pve: FakePve) -> None:  # noqa: F811
    base = studio.connect()
    pve.tasks = [
        {"upid": "UPID:pve:new:", "type": "qmstart", "starttime": 9, "endtime": 9, "status": "OK"},
        {"upid": "UPID:pve:screen:", "type": "vncproxy", "starttime": 4},
        {"upid": "UPID:pve:old:", "type": "vzdump", "starttime": 1},
    ]
    pve.log = [*(f"line {i}" for i in range(50)), "INFO:  12% (3.9 GiB of 32.0 GiB) in 3s", "x"]
    tasks = studio.http.get(f"{base}{NODE}/tasks").json()
    assert [(t["kind"], t["progress"]) for t in tasks] == [
        ("vncproxy", None),
        ("vzdump", 0.12),
        ("qmstart", None),
    ]
    # Only the end of the log is read, and not at all for a screen someone looks at.
    assert [f.get("start") for f in pve.called("GET", ".*/log")] == [None, "32"]


def test_a_vm_is_locked_and_unlocked(studio: Studio, pve: FakePve) -> None:  # noqa: F811
    base = studio.connect()
    pve.add(100)
    pve.containers[105] = ("web", "running")
    lock = f"{base}/vms/100/lock"
    assert studio.http.put(lock, json={"locked": True}).status_code == 204
    assert studio.http.get(f"{base}/vms").json()[0]["lock"] == "backup"
    # Already so: nothing is asked to the server, which would refuse.
    assert studio.http.put(lock, json={"locked": True}).status_code == 204
    assert studio.http.put(lock, json={"locked": False}).status_code == 204
    assert studio.http.get(f"{base}/vms").json()[0]["lock"] == ""
    sent = pve.called("PUT", "/nodes/pve/qemu/100/config")
    # The pretended server takes "delete" out as it applies it.
    assert sent == [{"lock": "backup"}, {"skiplock": "1"}]
    refused = studio.http.put(f"{base}/vms/105/lock", json={"locked": True})
    assert code(refused) == "pve.container"


def test_what_takes_room_on_a_storage(studio: Studio, pve: FakePve) -> None:  # noqa: F811
    base = studio.connect()
    pve.volumes = [
        {"volid": "local:iso/debian.iso", "content": "iso", "format": "iso", "size": 700},
        {"volid": "local:100/vm-100-disk-0.qcow2", "content": "images", "format": "qcow2",
         "size": 9000, "used": 1200, "vmid": 100},
        {"volid": "local:vm-101-disk-0", "content": "images", "format": "raw",
         "size": "4000", "vmid": "101"},
    ]  # fmt: skip
    found = studio.http.get(f"{base}/nodes/pve/storages/local").json()
    assert [(v["name"], v["vmid"], v["size"], v["used"]) for v in found] == [
        ("vm-100-disk-0.qcow2", 100, 9000, 1200),
        ("vm-101-disk-0", 101, 4000, None),
        ("debian.iso", None, 700, None),
    ]
    assert code(studio.http.get(f"{base}/nodes/pve/storages/a,b")) == "pve.bad_value"


def test_locks_and_tags(studio: Studio, pve: FakePve) -> None:  # noqa: F811
    base = studio.connect()
    pve.add(100, lock="clone", tags="prod;web;test-long_name")
    pve.add(101, lock="suspended")
    pve.options = {"tag-style": {"color-map": "prod:d00000:ffffff;web:00aa55;bad:zz"}}
    busy, asleep = studio.http.get(f"{base}/vms").json()
    assert (busy["lock"], busy["state"]) == ("clone", "shutoff")
    assert (asleep["lock"], asleep["state"], asleep["tags"]) == ("", "suspended", [])
    assert busy["tags"] == [
        {"name": "prod", "color": "#d00000", "text": "#ffffff"},
        {"name": "web", "color": "#00aa55", "text": "#ffffff"},
        # No colour chosen: the one the web interface of the server works out.
        {"name": "test-long_name", "color": "#e86687", "text": "#ffffff"},
    ]


def test_a_full_clone_goes_where_it_is_asked(studio: Studio, pve: FakePve) -> None:  # noqa: F811
    base = studio.connect()
    pve.add(100, template=1)
    clone = f"{base}/vms/100/clone"
    asked = {"name": "copy", "vmid": 250, "storage": "nas", "pool": "lab"}
    done = studio.finish(studio.http.post(clone, json=asked))
    assert done["result"] == {"vmid": 250, "name": "copy"}
    [form] = pve.called("POST", "/nodes/pve/qemu/100/clone")
    assert form == {"newid": "250", "name": "copy", "full": "1", "storage": "nas", "pool": "lab"}
    for wrong, expected in (
        ({"full": False, "storage": "nas"}, "pve.linked_storage"),
        ({"storage": "nas,x=1"}, "pve.bad_value"),
        ({"pool": "lab&x"}, "pve.bad_value"),
    ):
        refused = studio.http.post(clone, json={"name": "copy", **wrong})
        assert code(refused) == expected


def test_a_clone_tells_its_progress_and_stops_on_the_server(
    studio: Studio,  # noqa: F811
    pve: FakePve,  # noqa: F811
) -> None:
    base = studio.connect()
    pve.add(100)
    pve.endless, pve.log = True, ["transferred 1.5 GiB of 3.0 GiB (50.00%)"]
    task = studio.http.post(f"{base}/vms/100/clone", json={"name": "copy"}).json()["id"]
    for _ in range(300):
        if studio.http.get(f"/api/tasks/{task}").json()["progress"] == 0.5:
            break
        time.sleep(0.01)
    else:
        raise AssertionError("no progress")
    studio.http.post(f"/api/tasks/{task}/cancel")
    for _ in range(300):
        state = studio.http.get(f"/api/tasks/{task}").json()["state"]
        if state != "running":
            break
        time.sleep(0.01)
    assert state == "cancelled"
    assert len(pve.called("DELETE", "/nodes/pve/tasks/.*")) == 1


def test_a_server_has_the_name_the_person_gives_it(studio: Studio, pve: FakePve) -> None:  # noqa: F811
    base = studio.connect()
    other = studio.connect(username="lea@pve")
    assert studio.http.patch(base, json={"name": "  Baie du haut "}).status_code == 204
    assert studio.http.patch(base, json={"name": "a\nb"}).status_code == 422
    assert studio.http.patch(base, json={"name": "x" * 65}).status_code == 422
    assert studio.http.patch(base + "0", json={"name": "x"}).status_code == 404
    # Signing in again keeps the name, and the place in the list.
    studio.sign_in()
    listed = studio.http.get("/api/pve/servers").json()
    assert [(s["id"], s["name"]) for s in listed] == [
        (base.rpartition("/")[2], "Baie du haut"),
        (other.rpartition("/")[2], ""),
    ]


def test_the_journal_of_a_server(studio: Studio, pve: FakePve) -> None:  # noqa: F811
    base = studio.connect()
    rows = studio.http.get(f"{base}{NODE}/log").json()
    assert [r["text"] for r in rows] == ["pvedaemon: two", "pvedaemon: one"]


def test_an_image_is_sent(studio: Studio, pve: FakePve, tmp_path: Path) -> None:  # noqa: F811
    base = studio.connect()
    image = tmp_path / "my image.iso"
    image.write_bytes(b"disc")
    url = f"{base}{NODE}/images"
    done = studio.finish(studio.http.post(url, json={"storage": "local", "path": str(image)}))
    # The server renames what it does not take: the volume told is the real one.
    assert done["result"] == {"volume": "local:iso/my_image.iso"}
    assert pve.uploads == {"local:iso/my_image.iso": b"disc"}
    for path in (tmp_path / "missing.iso", tmp_path):
        refused = studio.http.post(url, json={"storage": "local", "path": str(path)})
        assert code(refused) == "pve.bad_file"
    secret = tmp_path / "id_ed25519"
    secret.write_text("key")
    refused = studio.http.post(url, json={"storage": "local", "path": str(secret)})
    assert code(refused) == "pve.bad_file"
    # The disc a VM may be using is not replaced.
    refused = studio.http.post(url, json={"storage": "local", "path": str(image)})
    assert code(refused) == "pve.file_exists"

    image = image.rename(tmp_path / "other.iso")
    # The server holds it twice: where it receives it, then in its storage.
    pve.free = 7
    refused = studio.http.post(url, json={"storage": "local", "path": str(image)})
    assert code(refused) == "pve.no_space_there"

    volume = {"volume": "local:iso/my_image.iso"}
    assert studio.http.delete(url, params=volume).status_code == 204
    assert code(studio.http.delete(url, params={"volume": "local:vm-1-disk-0"})) == "pve.bad_value"


def test_each_file_goes_where_its_kind_does(studio: Studio, pve: FakePve, tmp_path: Path) -> None:  # noqa: F811
    url = f"{studio.connect()}{NODE}/images"

    def send(name: str) -> Any:
        (tmp_path / name).write_bytes(b"x")
        return studio.http.post(url, json={"storage": "local", "path": str(tmp_path / name)})

    assert studio.finish(send("vm.OVA"))["result"] == {"volume": "local:import/vm.OVA"}
    assert code(send("alpine.tar.zst")) == "pve.storage_refuses"
    pve.content += ",vztmpl"
    done = studio.finish(send("alpine.tar.zst"))
    assert done["result"] == {"volume": "local:vztmpl/alpine.tar.zst"}
    assert studio.http.delete(url, params=done["result"]).status_code == 204


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({"url": "file:///etc/passwd"}, "pve.bad_url"),
        ({"name": "../a.iso"}, "pve.bad_image"),
        ({"sha256": "abc"}, "pve.bad_checksum"),
    ],
)
def test_a_wrong_download_is_refused(
    studio: Studio,  # noqa: F811
    pve: FakePve,  # noqa: F811
    values: dict[str, str],
    expected: str,
) -> None:
    base = studio.connect()
    body = {"storage": "local", "url": "https://example.org/a.iso", "name": "a.iso", **values}
    assert code(studio.http.post(f"{base}{NODE}/images/url", json=body)) == expected
    assert not pve.called("POST", ".*download-url")


def test_networks_are_edited(studio: Studio, pve: FakePve) -> None:  # noqa: F811
    base = studio.connect()
    url = f"{base}{NODE}/networks"
    new = {"name": "vmbr1", "cidr": "10.9.0.1/24", "comment": "lab"}
    assert studio.http.post(url, json=new).status_code == 204
    found = studio.http.get(url).json()
    assert found["pending"] == "+changed"
    assert [(n["name"], n["editable"]) for n in found["networks"]] == [
        ("vmbr0", True), ("vmbr1", True), ("eno1", False),
    ]  # fmt: skip
    # What is emptied goes, what is not shown stays.
    pve.networks["vmbr1"]["mtu"] = "9000"
    assert studio.http.put(f"{url}/vmbr1", json={"vlan_aware": True}).status_code == 204
    assert pve.networks["vmbr1"] == {
        "type": "bridge", "autostart": "1", "bridge_vlan_aware": "1", "mtu": "9000",
    }  # fmt: skip
    assert studio.http.post(f"{base}{NODE}/apply-networks").status_code == 204
    assert studio.http.get(url).json()["pending"] == ""
    assert code(studio.http.put(f"{url}/eno1", json={})) == "pve.not_editable"
    assert code(studio.http.post(url, json={"name": "a/b"})) == "pve.bad_iface"
    assert code(studio.http.post(url, json={"name": "vmbr2", "cidr": "10.0.0.1"})) == (
        "pve.bad_address"
    )
    assert studio.http.delete(f"{url}/vmbr1").status_code == 204


def test_a_storage_accepts_imports(studio: Studio, pve: FakePve) -> None:  # noqa: F811
    pve.content = "iso,images"
    base = studio.connect()
    for _ in range(2):
        assert studio.http.post(f"{base}/storages/local/imports").status_code == 204
    assert pve.content == "iso,images,import"


def _machine(studio: Studio, pve: FakePve) -> str:  # noqa: F811
    pve.add(
        100,
        scsi0="local:vm-100-disk-0,size=8G,iothread=1",
        ide2="local:iso/debian.iso,media=cdrom",
        net0="virtio=BC:24:11:00:00:01,bridge=vmbr0,tag=5,queues=4",
        cpu="host,flags=+aes",
        boot="order=scsi0;ide2",
        tags="b;a",
    )
    return f"{studio.connect()}/vms/100"


def test_the_hardware_is_read(studio: Studio, pve: FakePve) -> None:  # noqa: F811
    vm = _machine(studio, pve)
    shown = studio.http.get(f"{vm}/hardware").json()
    assert [(d["key"], d["kind"]) for d in shown["drives"]] == [
        ("ide2", "cdrom"), ("scsi0", "disk"),
    ]  # fmt: skip
    assert (shown["nics"][0]["mac"], shown["nics"][0]["vlan"]) == ("BC:24:11:00:00:01", 5)
    assert (shown["cpu"], shown["boot"], shown["pending"]) == (
        "host",
        ["scsi0", "ide2"],
        ["memory"],
    )


def test_disks_are_added_and_removed(studio: Studio, pve: FakePve) -> None:  # noqa: F811
    vm = _machine(studio, pve)
    body = {"digest": "d1", "storage": "local", "size_gib": 4, "discard": True, "ssd": True}
    assert studio.http.post(f"{vm}/disks", json=body).json() == {"key": "scsi1"}
    assert pve.vms[100]["scsi1"] == "local:4,discard=on,ssd=1"
    assert (
        studio.http.post(f"{vm}/disks", json={**body, "bus": "virtio"}).json()["key"] == "virtio0"
    )
    assert "ssd" not in pve.vms[100]["virtio0"]
    # Someone else changed the VM since it was read.
    assert studio.http.post(f"{vm}/disks", json={**body, "digest": "old"}).status_code == 409

    assert studio.http.delete(f"{vm}/drives/scsi1", params={"digest": "d1"}).status_code == 204
    assert not pve.called("PUT", ".*/unlink")  # taken out, its data kept
    gone = {"digest": "d1", "erase": True}
    assert studio.http.delete(f"{vm}/drives/scsi0", params=gone).status_code == 204
    assert pve.called("PUT", ".*/unlink") == [{"idlist": "scsi0", "force": "1"}]
    stale = {"digest": "old", "erase": True}
    assert studio.http.delete(f"{vm}/drives/virtio0", params=stale).status_code == 409
    assert "virtio0" in pve.vms[100]
    assert code(studio.http.delete(f"{vm}/drives/name", params=gone)) == "pve.no_device"


def test_a_detached_disk_is_plugged_again(studio: Studio, pve: FakePve) -> None:  # noqa: F811
    vm = _machine(studio, pve)
    pve.vms[100]["unused0"] = "local:vm-100-disk-1"
    body = {"digest": "d1", "bus": "sata"}
    answer = studio.http.post(f"{vm}/disks/unused0/attach", json=body)
    assert answer.json() == {"key": "sata0"}
    assert pve.vms[100]["sata0"] == "local:vm-100-disk-1"
    assert code(studio.http.post(f"{vm}/disks/scsi0/attach", json=body)) == "pve.bad_value"


def test_discs_and_network_cards(studio: Studio, pve: FakePve) -> None:  # noqa: F811
    vm = _machine(studio, pve)
    assert studio.http.put(f"{vm}/cdroms/ide2", json={"digest": "d1"}).status_code == 204
    assert pve.vms[100]["ide2"] == "none,media=cdrom"
    assert code(studio.http.put(f"{vm}/cdroms/scsi0", json={"digest": "d1"})) == "pve.bad_value"
    bad = {"digest": "d1", "volume": "local:iso/a.iso,file=/etc/shadow"}
    assert code(studio.http.put(f"{vm}/cdroms/ide2", json=bad)) == "pve.bad_value"

    nic = {"digest": "d1", "model": "e1000", "bridge": "vmbr1", "connected": False}
    assert studio.http.put(f"{vm}/nics/net0", json=nic).status_code == 204
    # The address and what is not shown are kept.
    assert pve.vms[100]["net0"] == "e1000=BC:24:11:00:00:01,bridge=vmbr1,link_down=1,queues=4"
    assert studio.http.post(f"{vm}/nics", json=nic).json() == {"key": "net1"}
    assert studio.http.delete(f"{vm}/nics/net1", params={"digest": "d1"}).status_code == 204
    assert "net1" not in pve.vms[100]
    assert code(studio.http.post(f"{vm}/nics", json={**nic, "bridge": "a,b=c"})) == "pve.bad_value"


def test_options_change_alone(studio: Studio, pve: FakePve) -> None:  # noqa: F811
    vm = _machine(studio, pve)
    body = {"digest": "d1", "cpu": "x86-64-v3", "notes": "", "tags": ["lab"], "boot": ["ide2"]}
    pve.vms[100]["description"] = "old"
    assert studio.http.put(vm, json=body).status_code == 204
    config = pve.vms[100]
    assert (config["cpu"], config["tags"], config["boot"]) == (
        "x86-64-v3,flags=+aes", "lab", "order=ide2",
    )  # fmt: skip
    assert "description" not in config
    assert config["memory"] == "2048"
    for wrong in ({"boot": ["digest"]}, {"tags": ["a b"]}, {"cpu": "a,b"}, {"display": "x"}):
        assert code(studio.http.put(vm, json={"digest": "d1", **wrong})) == "pve.bad_value"


def test_a_vm_is_paused_or_saved(studio: Studio, pve: FakePve) -> None:  # noqa: F811
    vm = _machine(studio, pve)
    for action in ("pause", "suspend", "resume"):
        assert studio.http.post(f"{vm}/power", json={"action": action}).status_code == 204
    assert pve.called("POST", ".*/status/suspend") == [{}, {"todisk": "1"}]
    assert len(pve.called("POST", ".*/status/resume")) == 1


def test_snapshots_on_the_server(studio: Studio, pve: FakePve) -> None:  # noqa: F811
    vm = _machine(studio, pve)
    url = f"{vm}/snapshots"
    studio.finish(studio.http.post(url, json={"name": "before", "description": "x"}))
    assert [(s["name"], s["current"]) for s in studio.http.get(url).json()] == [("before", True)]
    assert studio.finish(studio.http.post(f"{url}/before/revert"))["state"] == "done"
    assert studio.finish(studio.http.delete(f"{url}/before"))["state"] == "done"
    assert studio.http.get(url).json() == []
    assert code(studio.http.post(url, json={"name": "current"})) == "pve.bad_snapshot_name"


def test_a_vm_is_created_with_every_choice(studio: Studio, pve: FakePve) -> None:  # noqa: F811
    base = studio.connect()
    body: dict[str, Any] = {
        "node": "pve", "name": "web", "memory_mib": 1024, "cores": 2, "storage": "local",
        "disk_gib": 8, "bridge": "vmbr0", "vmid": 321, "pool": "lab", "sockets": 2, "cpu": "host",
        "machine": "i440fx", "display": "virtio", "disk_format": "qcow2", "vlan": 7,
        "firewall": True, "autostart": True, "tags": ["web"],
    }  # fmt: skip
    assert studio.http.post(f"{base}/vms", json=body).json()["vmid"] == 321
    made = pve.vms[321]
    assert made["net0"] == "virtio,bridge=vmbr0,tag=7,firewall=1"
    assert made["scsi0"] == "local:8,format=qcow2"
    assert (made["pool"], made["onboot"], made["vga"]) == ("lab", "1", "virtio,clipboard=vnc")
    assert "machine" not in made
    assert code(studio.http.post(f"{base}/vms", json={**body, "pool": "a b"})) == "pve.bad_value"


def test_a_shell_key_is_good_once(studio: Studio, pve: FakePve) -> None:  # noqa: F811
    base = studio.connect()
    key = studio.http.post(f"{base}{NODE}/shell").json()["key"]
    tickets: remote.ConsoleTickets = studio.http.app.state.pve_tickets  # type: ignore[attr-defined]
    server = base.rpartition("/")[2]
    assert tickets.take(key, "other") is None
    key = studio.http.post(f"{base}{NODE}/shell").json()["key"]
    ticket = tickets.take(key, server)
    assert ticket is not None
    assert (ticket.user, ticket.password) == ("root@pam", "PVEVNC:t")
    assert ticket.path == "/nodes/pve/vncwebsocket?port=5901&vncticket=PVEVNC%3At"
    assert tickets.take(key, server) is None


def test_what_a_terminal_sends() -> None:
    assert console._typed("é\n".encode()) == b"0:3:\xc3\xa9\n"
    assert console._resized('{"cols": 80, "rows": 24}') == b"1:80:24:"
    for wrong in ("", "[]", '{"cols": 80}', '{"cols": 0, "rows": 24}'):
        assert console._resized(wrong) is None


def test_the_flags_of_a_display() -> None:
    assert hardware._display("std,clipboard=vnc,memory=32", "virtio") == (
        "virtio,clipboard=vnc,memory=32"
    )
    assert hardware._display("type=std,clipboard=vnc", "qxl") == "qxl"
