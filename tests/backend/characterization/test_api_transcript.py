"""Characterization: the HTTP API and what it asks libvirt, frozen.

One long scenario drives the API the way the interface does, on a private
libvirt test driver, and writes a transcript: for every request its status,
its answer, and every change sent to libvirt with its XML. The transcript
must stay identical while the code behind the API is reorganised.
"""

from __future__ import annotations

import getpass
import json
import re
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from kvmstudio import __version__
from kvmstudio.app import create_app
from kvmstudio.backend.linux import networks
from kvmstudio.backend.linux.connection import LibvirtConnection
from kvmstudio.config import Config, IsoLibrary, LibvirtSettings, StorageSettings

from .recorder import NODE_XML, Recorder, compare, deterministic, recording, same_environment

TOKEN = "characterization"


_TIMES = {"mtime", "created", "creation_time", "time", "started", "finished"}


def stable(data: Any) -> Any:
    """The answer without what changes from one run to the next.

    File times are replaced, and lists that libvirt returns in the order of a
    hash table (VMs, networks, snapshots) are sorted: their order was never
    guaranteed.
    """
    if isinstance(data, dict):
        return {
            k: ("<TIME>" if k in _TIMES and isinstance(v, (int, float)) else stable(v))
            for k, v in data.items()
        }
    if isinstance(data, list):
        items = [stable(v) for v in data]
        if items and all(isinstance(v, dict) for v in items):
            for key in ("uuid", "name"):
                if all(key in v for v in items):
                    return sorted(items, key=lambda v: str(v[key]))
        return items
    return data


class Scenario:
    def __init__(self, client: TestClient, rec: Recorder) -> None:
        self.client = client
        self.rec = rec
        self.lines: list[str] = []

    def __call__(
        self,
        method: str,
        path: str,
        body: Any = None,
        *,
        params: dict[str, Any] | None = None,
        volatile: bool = False,
        wait_task: bool = False,
    ) -> Any:
        self.rec.take()
        resp = self.client.request(
            method, path, json=body, params=params, headers={"Authorization": f"Bearer {TOKEN}"}
        )
        try:
            data = resp.json()
        except ValueError:
            data = resp.text
        task = None
        if wait_task and resp.status_code < 300 and isinstance(data, dict) and "kind" in data:
            # The answer is the task as it starts; where it stands then is a race.
            task = self._wait(data["id"])
            data = {k: (v if k in ("id", "kind") else "<LIVE>") for k, v in data.items()}
        shown = f"{method} {path}" + (f" {json.dumps(params, sort_keys=True)}" if params else "")
        self.lines.append(f"### {self.rec.normalize(shown)}")
        if body is not None:
            self.lines.append("request: " + self.rec.normalize(json.dumps(body, sort_keys=True)))
        self.lines.append(f"status: {resp.status_code}")
        if not volatile:
            text = json.dumps(stable(data), sort_keys=True, indent=1, ensure_ascii=False)
            self.lines.append("answer: " + self.rec.normalize(text))
        if task is not None:
            text = json.dumps(stable(task), sort_keys=True, indent=1, ensure_ascii=False)
            self.lines.append("task: " + self.rec.normalize(text))
        for call in self.rec.take():
            self.lines.append(
                ("host: " + call[5:]) if call.startswith("exec ") else ("libvirt: " + call)
            )
        self.lines.append("")
        return data

    def _wait(self, task_id: str) -> Any:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            state = self.client.get(
                f"/api/tasks/{task_id}", headers={"Authorization": f"Bearer {TOKEN}"}
            ).json()
            if state.get("state") not in ("queued", "running", "pending"):
                return state
            time.sleep(0.05)
        raise AssertionError(f"task {task_id} still running")

    def file(self, label: str, path: Path) -> None:
        text = path.read_text(encoding="utf-8") if path.exists() else "<absent>"
        self.lines.append(f"### file {label}\n{self.rec.normalize(text)}\n")


@pytest.fixture
def scenario(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    same_environment()
    deterministic(monkeypatch)
    # The computer's own address has no place in the references.
    monkeypatch.setattr(networks, "host_addresses", lambda: ["192.0.2.10"])
    # Nor the bridges of whoever runs the tests.
    monkeypatch.setattr(networks, "interface_names", lambda: {"lo"})
    data = tmp_path / "data"
    iso = tmp_path / "iso"
    iso.mkdir()
    (iso / "debian-13-netinst.iso").write_bytes(b"\0" * 4096)
    (iso / "Win11_24H2.iso").write_bytes(b"\0" * 4096)
    (iso / "OPNsense-25.1-dvd-amd64.iso").write_bytes(b"\0" * 4096)
    # A test driver of its own, fresh: the URI takes no space, the repository path may.
    node = tmp_path / "node.xml"
    node.write_bytes(NODE_XML.read_bytes())
    config_path = tmp_path / "config" / "kvm-studio" / "config.toml"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config = Config(
        libvirt=LibvirtSettings(uri=f"test://{node}"),
        storage=StorageSettings(vm_default_location=data),
        iso_libraries=[IsoLibrary(name="ISO", path=iso)],
    )
    conn = LibvirtConnection(f"test://{node}")
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "index.html").write_text("<!doctype html><title>KVM Studio</title>")
    app = create_app(
        config, conn, TOKEN, mode="web", frontend_dir=frontend, config_path=config_path
    )
    with recording(monkeypatch) as rec:
        rec.replacements = [
            (str(tmp_path), "<TMP>"),
            (__version__, "<VERSION>"),
            (getpass.getuser(), "<USER>"),
        ]
        with TestClient(app, base_url="http://127.0.0.1") as client:
            yield Scenario(client, rec), tmp_path, config_path
    conn.close()


def test_api_transcript(scenario: Any) -> None:
    s, tmp, config_path = scenario
    iso = tmp / "iso"

    # Read-only views.
    s("GET", "/api/health")
    s("GET", "/api/info", volatile=True)
    s("GET", "/api/auth/me")
    s("GET", "/api/profiles")
    for name in ("Win11_24H2.iso", "debian-13-netinst.iso", "OPNsense-25.1-dvd-amd64.iso", "x.iso"):
        s("GET", "/api/profiles/guess", params={"iso": str(iso / name)})
    s("GET", "/api/host")
    s("GET", "/api/vms")
    s("GET", "/api/library")
    s("GET", "/api/networks")
    s("GET", "/api/preferences")
    s("GET", "/api/isos")
    s("GET", "/api/files", params={"path": str(iso), "kind": "disk"})
    s("GET", "/api/setup", volatile=True)
    s("GET", "/api/sharing")
    s("GET", "/api/usb", volatile=True)
    s("GET", "/api/session/running")

    # The VM of the test driver.
    test = "6695eb01-f6a4-8304-79aa-97f2502e193f"
    s("GET", f"/api/vms/{test}/hardware")
    s("GET", f"/api/vms/{test}/options")
    s("GET", f"/api/vms/{test}/display")
    s("GET", f"/api/vms/{test}/snapshots")
    s("GET", f"/api/vms/{test}/snapshots/limits")
    s("GET", f"/api/vms/{test}/agent")
    s("GET", f"/api/vms/{test}/deletion-plan")
    s("GET", f"/api/vms/{test}/linked-clones")
    s("GET", f"/api/vms/{test}/guest-tools")
    s("GET", "/api/vms/00000000-0000-0000-0000-000000000000/hardware")

    # Folders of the library.
    s("POST", "/api/library/folders", {"path": "Lab"})
    s("POST", "/api/library/folders", {"path": "Lab/Firewalls"})
    s("POST", "/api/library/folders", {"path": "Servers"})
    s("POST", "/api/library/folders", {"path": "../escape"})
    s("PUT", "/api/library/order", {"parent": "", "names": ["Servers", "Lab"]})
    s("GET", "/api/library")

    # New VMs, one per kind of guest.
    base = {"disk_gib": 8, "disk_bus": "virtio", "memory_mib": 2048, "vcpus": 2}
    created: dict[str, str] = {}
    kinds: list[tuple[str, str, str | None, dict[str, Any]]] = [
        ("Debian", "linux", "debian-13-netinst.iso", {}),
        (
            "Win11",
            "windows11",
            "Win11_24H2.iso",
            {
                "disk_bus": "sata",
                "memory_mib": 4096,
                "uefi": True,
                "secure_boot": True,
                "tpm": True,
            },
        ),
        ("Win10", "windows10", "Win11_24H2.iso", {"disk_bus": "sata", "uefi": True}),
        ("Server", "windows-server", None, {"disk_bus": "sata", "disk_format": "raw"}),
        (
            "FW",
            "firewall",
            "OPNsense-25.1-dvd-amd64.iso",
            {"nics": [{"network": "default", "model": "virtio"}] * 3},
        ),
        ("Nested", "nested", None, {"memory_mib": 8192, "vcpus": 4}),
        ("Other", "other", None, {"disk_bus": "ide", "disk_gib": 1, "preallocate": True}),
    ]
    for name, profile, iso_name, extra in kinds:
        body = {**base, "name": name, "profile": profile, "folder": "Lab", **extra}
        if iso_name:
            body["iso"] = str(iso / iso_name)
        answer = s("POST", "/api/vms", body, wait_task=True)
        if isinstance(answer, dict) and "uuid" in answer:
            created[name] = answer["uuid"]
    s("POST", "/api/vms", {**base, "name": "bad/name", "profile": "linux"})
    s("POST", "/api/vms", {**base, "name": "Debian", "profile": "linux"})
    s("GET", "/api/vms")
    s("GET", "/api/library")

    vm = created.get("Debian", test)
    win = created.get("Win11", test)
    fw = created.get("FW", test)
    for uuid in (vm, win, fw):
        s("GET", f"/api/vms/{uuid}/hardware")
        s("GET", f"/api/vms/{uuid}/options")
        s("GET", f"/api/vms/{uuid}/display")

    # Hardware.
    s("PUT", f"/api/vms/{vm}/hardware/cpu-memory", {"memory_mib": 3072, "vcpus": 3})
    s("PUT", f"/api/vms/{vm}/hardware/cpu-memory", {"memory_mib": 3070, "vcpus": 3})
    s("PUT", f"/api/vms/{vm}/notes", {"notes": "lab router, WAN on default"})
    nic = s("POST", f"/api/vms/{vm}/nics", {"network": "default", "model": "e1000e"})
    hw = s("GET", f"/api/vms/{vm}/hardware")
    macs = [n["mac"] for n in hw.get("nics", [])] if isinstance(hw, dict) else []
    if macs:
        s("PATCH", f"/api/vms/{vm}/nics/{macs[-1]}", {"connected": False})
        s("PATCH", f"/api/vms/{vm}/nics/{macs[-1]}", {"model": "virtio"})
        s("POST", f"/api/vms/{vm}/nics/{macs[-1]}/new-mac")
        hw = s("GET", f"/api/vms/{vm}/hardware")
        macs = [n["mac"] for n in hw.get("nics", [])]
        s("DELETE", f"/api/vms/{vm}/nics/{macs[-1]}")
    del nic
    s("POST", f"/api/vms/{vm}/cdroms", {"path": None})
    hw = s("GET", f"/api/vms/{vm}/hardware")
    cds = [c["target"] for c in hw.get("cdroms", [])] if isinstance(hw, dict) else []
    if cds:
        s("PUT", f"/api/vms/{vm}/cdroms/{cds[0]}", {"path": str(iso / "Win11_24H2.iso")})
        s("PUT", f"/api/vms/{vm}/cdroms/{cds[0]}", {"path": None})
        s("PUT", f"/api/vms/{vm}/cdroms/{cds[0]}", {"path": "/etc/passwd"})
        s("DELETE", f"/api/vms/{vm}/cdroms/{cds[-1]}")
    s("GET", f"/api/vms/{vm}/disks-folder")
    s(
        "POST",
        f"/api/vms/{vm}/disks",
        {"bus": "virtio", "size_gib": 4, "format": "qcow2"},
        wait_task=True,
    )
    s(
        "POST",
        f"/api/vms/{vm}/disks",
        {"bus": "sata", "size_gib": 2, "format": "raw"},
        wait_task=True,
    )
    hw = s("GET", f"/api/vms/{vm}/hardware")
    disks = [d["target"] for d in hw.get("disks", [])] if isinstance(hw, dict) else []
    if disks:
        s("GET", f"/api/vms/{vm}/disks/{disks[-1]}")
        s("POST", f"/api/vms/{vm}/disks/{disks[-1]}/expand", {"gib": 3}, wait_task=True)
        s("POST", f"/api/vms/{vm}/disks/{disks[0]}/expand", {"gib": 20}, wait_task=True)
        s("DELETE", f"/api/vms/{vm}/disks/{disks[-1]}", params={"delete_file": True})
    s("GET", f"/api/vms/{vm}/hardware")

    # Options.
    s(
        "PUT",
        f"/api/vms/{vm}/options",
        {"autostart": True, "on_reboot": "destroy", "on_crash": "restart"},
    )
    s("PUT", f"/api/vms/{vm}/options", {"boot_menu": True})
    opts = s("GET", f"/api/vms/{vm}/options")
    boot = opts.get("boot") if isinstance(opts, dict) else None
    if boot:
        s("PUT", f"/api/vms/{vm}/options", {"boot": list(reversed(boot))})
    s("PUT", f"/api/vms/{vm}/options", {"clipboard": False})
    s("PUT", f"/api/vms/{vm}/options", {"profile": "windows10"})
    s("PUT", f"/api/vms/{vm}/options", {"firmware": "uefi"})
    s("PUT", f"/api/vms/{vm}/options", {"firmware": "uefi", "confirmed": True})
    s("PUT", f"/api/vms/{vm}/options", {"tpm": True, "confirmed": True})
    s("PUT", f"/api/vms/{win}/options", {"secure_boot": False, "confirmed": True})
    s("PUT", f"/api/vms/{win}/options", {"profile": "linux"})
    s("GET", f"/api/vms/{vm}/options")
    s("GET", f"/api/vms/{win}/options")

    # Display.
    s("POST", f"/api/vms/{fw}/display/vnc")
    s("POST", f"/api/vms/{fw}/display/clipboard")
    s("GET", f"/api/vms/{fw}/display")

    # Power.
    s("POST", f"/api/vms/{vm}/power/start")
    s("GET", "/api/session/running")
    s("PUT", f"/api/vms/{vm}/hardware/cpu-memory", {"memory_mib": 2048, "vcpus": 2})
    s("POST", f"/api/vms/{vm}/power/reboot")
    s("POST", f"/api/vms/{vm}/power/reset")
    s("POST", f"/api/vms/{vm}/power/shutdown")
    s("POST", f"/api/vms/{vm}/power/poweroff")
    s("POST", f"/api/vms/{vm}/power/poweroff", params={"force": True})
    s("POST", f"/api/vms/{vm}/power/start")
    s("POST", f"/api/vms/{vm}/power/start")

    # Snapshots.
    s("POST", f"/api/vms/{vm}/snapshots", {"name": "running", "memory": False}, wait_task=True)
    s("POST", f"/api/vms/{vm}/snapshots", {"name": "with-memory", "memory": True}, wait_task=True)
    s("POST", f"/api/vms/{vm}/power/poweroff", params={"force": True})
    s(
        "POST",
        f"/api/vms/{vm}/snapshots",
        {"name": "before", "description": "clean", "memory": False},
        wait_task=True,
    )
    s("POST", f"/api/vms/{vm}/snapshots", {"name": "bad name/", "memory": False})
    snaps = s("GET", f"/api/vms/{vm}/snapshots")
    s("POST", f"/api/vms/{vm}/snapshots/before/revert", wait_task=True)
    s("DELETE", f"/api/vms/{vm}/snapshots/with-memory", wait_task=True)
    s("GET", f"/api/vms/{vm}/snapshots")
    del snaps
    s("POST", f"/api/vms/{vm}/power/poweroff", params={"force": True})

    # Clones.
    s(
        "POST",
        f"/api/vms/{vm}/clone",
        {"kind": "full", "name": "Debian full", "folder": "Servers"},
        wait_task=True,
    )
    s(
        "POST",
        f"/api/vms/{vm}/clone",
        {"kind": "linked", "name": "Debian linked", "folder": "Servers"},
        wait_task=True,
    )
    s("POST", f"/api/vms/{vm}/clone", {"kind": "full", "name": "Debian", "folder": "Servers"})
    s("GET", f"/api/vms/{vm}/linked-clones")
    s("GET", "/api/vms")

    # Rename, move, tidy, delete.
    other = created.get("Other", test)
    s("PATCH", f"/api/vms/{other}", {"name": "Other renamed"})
    s("PATCH", f"/api/vms/{other}", {"name": "Debian"})
    s("POST", f"/api/vms/{other}/move", {"folder": "Servers"})
    s("GET", f"/api/vms/{other}/tidy")
    s("POST", f"/api/vms/{other}/tidy")
    s(
        "GET",
        "/api/library/folders/move-plan",
        params={"path": "Lab/Firewalls", "parent": "Servers"},
    )
    s(
        "POST",
        "/api/library/folders/move",
        {"path": "Lab/Firewalls", "parent": "Servers", "before": None},
    )
    s("POST", "/api/library/folders/rename", {"path": "Servers/Firewalls", "name": "Edge"})
    s("GET", "/api/library/folders/deletion-plan", params={"path": "Servers"})
    s("GET", f"/api/vms/{other}/deletion-plan")
    s("DELETE", f"/api/vms/{other}", params={"files": True})
    nested = created.get("Nested", test)
    s("DELETE", f"/api/vms/{nested}", params={"files": False})
    s("DELETE", "/api/library/folders", params={"path": "Servers/Edge"})
    s("GET", "/api/library")
    s("GET", "/api/vms")

    # Networks.
    s("GET", "/api/networks/suggestion", params={"kind": "host_only"}, volatile=True)
    s(
        "POST",
        "/api/networks",
        {
            "kind": "host_only",
            "subnet": "192.168.150.0/24",
            "name": "LAN-1",
            "dhcp": {"start": "192.168.150.100", "end": "192.168.150.200"},
        },
    )
    s("POST", "/api/networks", {"kind": "nat", "subnet": "10.20.0.0/24", "number": 9})
    s("GET", "/api/networks")
    s("POST", "/api/networks/default/plan", {"kind": "nat", "subnet": "192.168.123.0/24"})
    s(
        "PUT",
        "/api/networks/default/forwards",
        {"rules": [{"proto": "tcp", "host_port": 2222, "vm_ip": "192.168.122.10", "vm_port": 22}]},
    )
    s("GET", "/api/networks/default/forwards")
    s("PATCH", "/api/networks/default", {"autostart": False})
    s("POST", "/api/networks/default/rename", {"name": "renamed"})
    s("GET", "/api/networks/export")
    s("DELETE", "/api/networks/LAN-1")

    # Preferences, saved to a file.
    prefs = s("GET", "/api/preferences")
    if isinstance(prefs, dict):
        prefs = dict(prefs["config"]) if "config" in prefs else prefs
        prefs.setdefault("ui", {})["theme"] = "dark"
        s("PUT", "/api/preferences", prefs)
    s.file("config.toml", config_path)
    (tmp / "more").mkdir()
    s(
        "POST",
        "/api/preferences/iso-libraries",
        {"name": "More", "path": str(tmp / "more"), "recursive": True},
    )
    s("POST", "/api/preferences/iso-libraries/remove", {"path": str(tmp / "more")})
    s.file("config.toml after the ISO libraries", config_path)
    s.file("library folder order", tmp / "state" / "kvm-studio" / "library-order.json")

    # Import of disks found in a folder.
    for name in ("Old VM", "Old UEFI"):
        found = tmp / "found" / name
        found.mkdir(parents=True)
        subprocess.run(  # noqa: S603
            ["qemu-img", "create", "-q", "-f", "qcow2", str(found / f"{name}.qcow2"), "1G"],  # noqa: S607
            check=True,
        )
    (tmp / "found" / "Old UEFI" / "Old UEFI_VARS.fd").write_bytes(b"\0" * 4096)
    vms = s("GET", "/api/scan", params={"path": str(tmp / "found")})
    ids = sorted(v["id"] for v in vms) if isinstance(vms, list) else []
    choices = [{"id": i, "mode": "keep"} for i in ids]
    s("POST", "/api/scan/plan", {"path": str(tmp / "found"), "choices": choices})
    s("POST", "/api/scan/import", {"path": str(tmp / "found"), "choices": choices})

    # Guest tools CD.
    s("POST", f"/api/vms/{win}/guest-tools", {"family": "windows"}, wait_task=True)
    s("POST", f"/api/vms/{win}/guest-tools/eject")

    # Every VM as it ends.
    final = s("GET", "/api/vms")
    for entry in sorted(final, key=lambda v: v["uuid"]) if isinstance(final, list) else []:
        s("GET", f"/api/vms/{entry['uuid']}/hardware")
        s("GET", f"/api/vms/{entry['uuid']}/options")

    compare("api_transcript.txt", numbered_macs("\n".join(s.lines)))


def numbered_macs(text: str) -> str:
    """MAC addresses drawn at random, by libvirt or by us, numbered in order of appearance."""
    seen: dict[str, str] = {}

    def name(match: re.Match[str]) -> str:
        mac = match.group(0).lower()
        return seen.setdefault(mac, f"<MAC{len(seen) + 1}>")

    return re.sub(r"52:54:00(:[0-9a-fA-F]{2}){3}", name, text)
