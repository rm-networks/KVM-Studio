"""Use the installed Windows version as a person would: check the computer, open
the window, then through the server create a VM, start a Linux in it, use its
network, take a snapshot, clone it, go back, and delete everything.

Run by the Python of the installation:

    "C:\\Program Files\\KVM Studio\\python\\python.exe" windows-smoke.py
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from websockets.sync.client import ClientConnection, connect

from kvmstudio.auth.token import new_token
from kvmstudio.backend.windows.programs import find_programs
from kvmstudio.shell.backend_process import BackendProcess

ALPINE = "https://dl-cdn.alpinelinux.org/alpine/v3.25/releases/x86_64/alpine-virt-3.25.1-x86_64.iso"
ALPINE_SHA256 = "898a1dbca84095f8d154feb34c190d2e7d0c158057bf4013b41b666212d57352"
# Asks the TPM for eight random bytes, without the driver this small Linux has not.
# The answer says its length: 20 bytes, or 10 when it is only an error.
ASK_TPM = r"""cat > tpm.py << EOT
import ctypes, mmap, os, time
m = mmap.mmap(os.open('/dev/mem', os.O_RDWR | os.O_SYNC), 4096, offset=0xFED40000)
r = lambda at: ctypes.c_uint32.from_buffer(m, at)
r(8).value = 1; r(0x40).value = 1
for at, word in ((0x80, 0x180), (0x84, 0xC00), (0x88, 0x08007B01), (0x4C, 1)): r(at).value = word
time.sleep(1); print('TPM answers', r(0x84).value >> 8)
EOT
apk add -q --no-cache -X http://dl-cdn.alpinelinux.org/alpine/v3.25/main python3; python3 tpm.py"""
# What spice-webdavd does in a guest: one connection, cut into frames.
ASK_FOLDER = r"""cat > dav.py << EOT
import glob, os, struct, sys
name = next(n for n in glob.glob('/sys/class/virtio-ports/*/name')
            if 'webdav' in open(n).read())
port = os.open('/dev/' + name.split('/')[4], os.O_RDWR)
def ask(client, text):
    os.write(port, struct.pack('<qH', client, len(text)) + text)
    said = b''
    while True:
        head = b''
        while len(head) < 10: head += os.read(port, 10 - len(head))
        _, size = struct.unpack('<qH', head)
        if not size: return said
        data = b''
        while len(data) < size: data += os.read(port, size - len(data))
        said += data
end = b' HTTP/1.1\r\nConnection: close\r\n'
said = ask(1, b'GET /Shared/hello.txt' + end + b'\r\n')
print('read', said.split(b'\r\n\r\n')[1].decode())
said = ask(2, b'PUT /Shared/back.txt' + end + b'Content-Length: 4\r\n\r\nback')
print('written', said.split()[1].decode())
print('outside', ask(3, b'GET /Shared/..%5c..%5cconfig.toml' + end + b'\r\n').split()[1].decode())
EOT
python3 dav.py"""
# Emulated, a guest takes several minutes to start.
BOOT_SECONDS = 600


class Server:
    def __init__(self, port: int, token: str) -> None:
        self._where, self._token = f"127.0.0.1:{port}", token

    def ask(self, method: str, path: str, body: object = None) -> Any:
        request = urllib.request.Request(
            f"http://{self._where}/api{path}",
            method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=120) as answer:  # noqa: S310
                data = answer.read()
        except urllib.error.HTTPError as exc:
            raise SystemExit(f"{method} {path}: {exc.code} {exc.read().decode()}") from exc
        return json.loads(data) if data else None

    def task(self, method: str, path: str, body: object) -> dict[str, Any]:
        """Something long: asked, then followed to its end."""
        task = self.ask(method, path, body)
        while task["state"] == "running":
            time.sleep(0.5)
            task = self.ask("GET", f"/tasks/{task['id']}")
        if task["state"] != "done":
            raise SystemExit(f"{path}: {task}")
        return dict(task["result"])

    def state(self, uuid: str) -> str:
        return str(next(v["state"] for v in self.ask("GET", "/vms") if v["uuid"] == uuid))

    def socket(self, path: str) -> ClientConnection:
        return connect(
            f"ws://{self._where}/api{path}",
            origin=f"http://{self._where}",  # type: ignore[arg-type]
            subprotocols=["binary", f"kvmstudio.{self._token}"],  # type: ignore[list-item]
        )


def step(text: str) -> None:
    print(f"== {text}", flush=True)


def window(config: Path, **env: str) -> None:
    """The window opens, shows the page and closes by itself."""
    said = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "kvmstudio", "--config", str(config)],
        env={**os.environ, "KVMSTUDIO_SMOKE_SECONDS": "3", **env},
        capture_output=True,
        text=True,
        timeout=180,
    )
    print(said.stdout, said.stderr)
    if said.returncode or "SMOKE loaded" not in said.stdout:
        raise SystemExit(f"the window did not open ({said.returncode})")


def guest_image(folder: Path) -> Path:
    """A small Linux that runs from its CD and answers on the serial port."""
    image = folder / Path(ALPINE).name
    given = os.environ.get("SMOKE_ISO")
    if given:
        shutil.copy(given, image)
    else:
        urllib.request.urlretrieve(ALPINE, image)
    if hashlib.sha256(image.read_bytes()).hexdigest() != ALPINE_SHA256:
        raise SystemExit("not the expected guest image")
    return image


class Guest:
    """A session in the guest, typed on the serial console."""

    def __init__(self, server: Server, uuid: str) -> None:
        self._server, self._uuid = server, uuid
        server.ask("POST", f"/vms/{uuid}/power/start")
        self._listen()
        self._wait(b"login:", BOOT_SECONDS)
        self._line.send(b"root\n")
        self._wait(b"# ", 60)

    def _listen(self) -> None:
        self._line = self._server.socket(f"/vms/{self._uuid}/serial").__enter__()

    def back(self) -> None:
        """Another QEMU has the memory of the guest: its session goes on."""
        self._line.close()
        self._listen()
        self._line.send(b"\n")
        self._wait(b"# ", 60)

    def _wait(self, text: bytes, seconds: float) -> bytes:
        heard, deadline = b"", time.monotonic() + seconds
        while text not in heard:
            try:
                said = self._line.recv(timeout=max(0.1, deadline - time.monotonic()))
            except TimeoutError:
                raise SystemExit(f"{text!r} did not come: {heard[-1500:]!r}") from None
            heard += said if isinstance(said, bytes) else said.encode()
        return heard

    def run(self, command: str) -> str:
        # The mark is split in the command, so that its echo is not taken for the answer.
        self._line.send(f"{command}; echo EN''D\n".encode())
        return self._wait(b"END", 120).decode(errors="replace")

    def off(self) -> None:
        self._line.send(b"poweroff\n")
        deadline = time.monotonic() + 120
        while self._server.state(self._uuid) != "shutoff":
            if time.monotonic() > deadline:
                raise SystemExit("the guest does not shut down")
            time.sleep(1)
        self._line.close()


def memory_snapshots(server: Server, uuid: str, guest: Guest) -> None:
    step("snapshot of the memory, change, go back")
    # Works all along: what the processors and the clock are doing is kept as well.
    guest.run("(while :; do date +%s >> /tmp/times; sleep 1; done) & echo kept > /tmp/mark")
    server.task("POST", f"/vms/{uuid}/snapshots", {"name": "running", "memory": True})
    guest.run("echo lost > /tmp/mark; echo lost-text | dd of=/dev/vda conv=sync,fsync")
    for _ in range(2):  # the second time from a VM that came from the snapshot
        server.ask("POST", f"/vms/{uuid}/snapshots/running/revert")
        guest.back()
        said = guest.run(
            "cat /tmp/mark; head -c 10 /dev/vda; a=$(wc -l < /tmp/times); sleep 5;"
            " echo; echo more $(($(wc -l < /tmp/times) - a)); nproc;"
            " grep ^cpu[0-9] /proc/stat > /tmp/before; for c in 0 1 2 3; do"
            " timeout 3 sh -c 'while :; do :; done' & done; sleep 4;"
            " grep ^cpu[0-9] /proc/stat | cat /tmp/before - |"
            " awk '$1 in t && $2 > t[$1] + 30 {print $1, \"works\"} {t[$1] = $2}';"
            " wget -qO- http://example.com; dmesg | tail -5"
        )
        print(said)
        for wanted in ("kept", "first-text", "cpu0 works", "cpu3 works", "Example Domain"):
            if wanted not in said:
                raise SystemExit(f"after going back to its memory, the guest has no {wanted}")
        if not any(f"more {n}" in said for n in (4, 5, 6)):
            raise SystemExit("the clock of the guest does not run as it did")
        said = guest.run(ASK_TPM)
        if "TPM answers 20" not in said:
            raise SystemExit(f"the TPM does not work after going back: {said}")
    server.ask("DELETE", f"/vms/{uuid}/snapshots/running")


def guest_agent(server: Server, uuid: str, guest: Guest, folder: Path) -> None:
    step("guest agent: a script, a file to the guest and back")
    # Asked long before it is there, as when Windows installs itself: it still answers later.
    for _ in range(30):
        if server.ask("GET", f"/vms/{uuid}/agent")["responding"]:
            raise SystemExit("an agent answers before it is installed")
    guest.run(
        "apk add -q --no-cache -X http://dl-cdn.alpinelinux.org/alpine/v3.25/main"
        " -X http://dl-cdn.alpinelinux.org/alpine/v3.25/community qemu-guest-agent;"
        " p=$(grep -l guest_agent /sys/class/virtio-ports/*/name | cut -d/ -f5);"
        " mkdir -p /run /var/run; qemu-ga -d -m virtio-serial -p /dev/$p"
    )
    deadline = time.monotonic() + 60
    while not server.ask("GET", f"/vms/{uuid}/agent")["responding"]:
        if time.monotonic() > deadline:
            raise SystemExit(f"no guest agent: {guest.run('ps; ls /dev/vport*')}")
        time.sleep(1)
    script = {"name": "smoke", "language": "sh", "body": "echo from $(hostname) $((40 + 2))"}
    known = server.ask("POST", "/scripts", script)["id"]
    target = {"target": {"where": "local", "vm": uuid}}
    result = server.task("POST", f"/scripts/{known}/run", target)
    print(result)
    if "from localhost 42" not in result["output"]:
        raise SystemExit("the script did not run in the guest")
    server.ask("DELETE", f"/scripts/{known}")
    sent, back = folder / "sent", folder / "back"
    sent.mkdir()
    back.mkdir()
    data = os.urandom(300_000)
    (sent / "été 1.bin").write_bytes(data)
    asked = {"paths": [str(sent / "été 1.bin")], "folder": "/tmp"}  # noqa: S108
    print(server.task("POST", f"/vms/{uuid}/files/send", asked))
    asked = {"paths": ["/tmp/été 1.bin"], "folder": str(back)}  # noqa: S108
    print(server.task("POST", f"/vms/{uuid}/files/fetch", asked))
    if (back / "été 1.bin").read_bytes() != data:
        raise SystemExit("the file came back different")


def shared_folder(guest: Guest, shared: Path) -> None:
    step("shared folder")
    said = guest.run(ASK_FOLDER)
    print(said)
    for wanted in ("read from Windows", "written 201", "outside 404"):
        if wanted not in said:
            raise SystemExit(f"shared folder: no {wanted!r}")
    if (shared / "back.txt").read_text() != "back":
        raise SystemExit("what the guest wrote in the shared folder is not there")


def addresses(server: Server, uuid: str, guest: Guest, lease: str) -> None:
    step("an address kept for a card, then a VLAN")
    mac = server.ask("GET", f"/vms/{uuid}/hardware")["nics"][0]["mac"]
    kept = {"reservations": [{"mac": mac, "ip": f"{lease}77", "name": "smoke"}]}
    server.ask("PUT", "/networks/kvmnet8/reservations", kept)
    said = guest.run("udhcpc -n -q -i eth0; wget -qO- http://example.com")
    print(said)
    if f"lease of {lease}77" not in said or "Example Domain" not in said:
        raise SystemExit("the address kept for the card was not given")
    nat = next(n for n in server.ask("GET", "/networks") if n["name"] == "kvmnet8")
    settings = {"kind": "nat", "subnet": nat["subnet"], "dhcp": nat["dhcp"], "vlans": True}
    server.ask("PUT", "/networks/kvmnet8", settings)
    for vlans, expected in (([10], False), ([], True)):
        server.ask("PATCH", f"/vms/{uuid}/nics/{mac}", {"vlans": vlans})
        said = guest.run("udhcpc -n -q -t 3 -i eth0")
        print(said)
        if (f"lease of {lease}77" in said) is not expected:
            raise SystemExit(f"DHCP in the VLANs {vlans}: {not expected}")


def suspended(server: Server, uuid: str, guest: Guest) -> None:
    step("suspended when KVM Studio closes, then back")
    guest.run("echo awake > /tmp/asleep")
    print(server.ask("POST", "/session/running/suspend"))
    if server.state(uuid) != "shutoff":
        raise SystemExit("the VM still runs")
    if server.ask("GET", f"/vms/{uuid}/snapshots"):
        raise SystemExit("the suspension shows as a snapshot")
    server.ask("POST", f"/vms/{uuid}/power/start")
    guest.back()
    said = guest.run("cat /tmp/asleep; wget -qO- http://example.com")
    print(said)
    if "awake" not in said or "Example Domain" not in said:
        raise SystemExit("the VM did not go on where it was")


def virtual_machine(server: Server, folder: Path) -> None:
    print(json.dumps(server.ask("GET", "/setup")["checks"]))
    images = folder / "ISO"
    images.mkdir()
    image = guest_image(images)
    server.ask(
        "POST",
        "/preferences/iso-libraries",
        {"name": "ISO", "path": str(images), "recursive": False},
    )
    preferences = server.ask("GET", "/preferences")["config"]
    preferences["storage"]["vm_default_location"] = str(folder)
    server.ask("PUT", "/preferences", preferences)
    step(f"networks: {server.ask('POST', '/setup/networks')}")
    vm = {
        "name": "Été 1", "profile": "firewall", "disk_gib": 4, "disk_bus": "virtio",
        "memory_mib": 512, "vcpus": 4, "threads": 2, "uefi": True, "tpm": True, "iso": str(image),
        "nics": [{"network": "kvmnet8", "model": "virtio"}],
    }  # fmt: skip
    uuid = server.ask("POST", "/vms", vm)["uuid"]
    shared = folder / "Dossier partagé"
    shared.mkdir()
    (shared / "hello.txt").write_text("from Windows")
    given = {"name": "Shared", "path": str(shared)}
    server.ask("POST", f"/vms/{uuid}/passthrough/folders", given)
    step("start")
    guest = Guest(server, uuid)
    with server.socket(f"/vms/{uuid}/console") as display:
        if not bytes(display.recv(timeout=60)).startswith(b"RFB"):  # type: ignore[arg-type]
            raise SystemExit("no display")
    said = guest.run("ip link set eth0 up; udhcpc -n -i eth0; wget -qO- http://example.com")
    print(said)
    # The first network free on this computer: not always the same.
    nat = next(n for n in server.ask("GET", "/networks") if n["name"] == "kvmnet8")
    lease = nat["subnet"].rpartition(".")[0] + "."
    if f"lease of {lease}" not in said or "Example Domain" not in said:
        raise SystemExit("no network in the guest")
    said = guest.run("ls /sys/firmware/acpi/tables; nproc")
    print(said, guest.run("cat /sys/devices/system/cpu/cpu0/topology/thread_siblings_list"))
    if "TPM2" not in said or "4" not in said:
        raise SystemExit("no TPM, or not all the CPUs, in the guest")
    said = guest.run(ASK_TPM)
    print(said)
    if "TPM answers 20" not in said:
        raise SystemExit("the TPM does not work in the guest")
    guest.run("echo first-text | dd of=/dev/vda conv=sync,fsync")
    memory_snapshots(server, uuid, guest)
    shared_folder(guest, shared)
    suspended(server, uuid, guest)
    addresses(server, uuid, guest, lease)
    guest_agent(server, uuid, guest, folder)
    guest.off()
    step("snapshot, change, clone, go back")
    server.task("POST", f"/vms/{uuid}/snapshots", {"name": "before"})
    guest = Guest(server, uuid)
    guest.run("echo other-text | dd of=/dev/vda conv=sync,fsync")
    guest.off()
    copy = server.task("POST", f"/vms/{uuid}/clone", {"kind": "full", "name": "Été 2"})["uuid"]
    server.ask("POST", f"/vms/{uuid}/snapshots/before/revert")
    for which, text in ((uuid, "first-text"), (copy, "other-text")):
        guest = Guest(server, which)
        if text not in guest.run("head -c 10 /dev/vda"):
            raise SystemExit(f"the disk does not hold {text}")
        guest.off()
        print(server.ask("DELETE", f"/vms/{which}?files=true"))
    step("Secure Boot")
    uuid = server.ask("POST", "/vms", {**vm, "name": "Secure", "secure_boot": True})["uuid"]
    server.ask("POST", f"/vms/{uuid}/power/start")
    [variables] = (folder / "KVM-Studio" / "VM").rglob("*_VARS*")
    empty = find_programs().secure_variables.read_bytes()
    deadline = time.monotonic() + 120
    while variables.read_bytes() == empty:  # the firmware writes to them as it starts
        if time.monotonic() > deadline:
            raise SystemExit("the firmware of Secure Boot does not start")
        time.sleep(1)
    if server.state(uuid) != "running":
        raise SystemExit("the VM with Secure Boot stopped")
    server.ask("POST", f"/vms/{uuid}/power/poweroff")
    server.ask("DELETE", f"/vms/{uuid}?files=true")
    left = [str(f) for f in (folder / "KVM-Studio" / "VM").rglob("*")]
    if left or server.ask("GET", "/vms"):
        raise SystemExit(f"left behind: {left}")
    step("deleted")


def main() -> None:
    # The profile of an account whose name has an accent and a space.
    folder = Path(tempfile.mkdtemp(prefix="Rémi Été "))
    os.environ["LOCALAPPDATA"] = os.environ["APPDATA"] = str(folder)
    config = folder / "config.toml"
    step("window")
    window(config)
    window(config, QSG_RHI_BACKEND="opengl")
    window(config, QT_QUICK_BACKEND="software")
    token = new_token()
    backend = BackendProcess(config, "desktop", token)
    step("server")
    port = backend.start(timeout=120)
    try:
        virtual_machine(Server(port, token), folder)
    except BaseException:
        for log in folder.rglob("*.log"):
            print(f"-- {log.name}\n{log.read_text(errors='replace')[-3000:]}")
        raise
    finally:
        backend.stop()
    step("done")


if __name__ == "__main__":
    main()
