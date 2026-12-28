"""Measure virtual machines made by KVM Studio, next to the computer they run on.

Two small Linux VMs are created with the default settings, measured with fio, 7-Zip,
ping and iperf3, then deleted. With --windows-iso, a Windows Server is installed by Easy
Install and measured too. fio and 7-Zip run on the computer as well, on the same disk and
with as many threads, so that each figure can be read as a share of what the hardware
gives. docs/BENCHMARKS.md explains the figures.

    python tools/benchmark.py --folder ~/bench --fio fio --sevenzip 7z

Run by the Python that has KVM Studio: on Windows, the one of the installation.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import platform
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import quote

from websockets.sync.client import connect

from kvmstudio import __version__
from kvmstudio.auth.token import new_token
from kvmstudio.shell.backend_process import BackendProcess

ALPINE = "https://dl-cdn.alpinelinux.org/alpine/v3.25/releases/x86_64/alpine-virt-3.25.1-x86_64.iso"
MIRROR = "http://dl-cdn.alpinelinux.org/alpine/v3.25"
FIO = "https://github.com/axboe/fio/releases/download/fio-3.43/fio-3.43-x64.msi"
SEVENZIP = "https://github.com/ip7z/7zip/releases/download/26.06/7z2606-x64.msi"
VCPUS = 2
EDITION = os.environ.get("BENCH_EDITION", "Desktop Experience")
SIZE = os.environ.get("BENCH_SIZE", "2G")
# The NAT network the first-run assistant makes.
NETWORK = os.environ.get("BENCH_NETWORK", "kvmnet8")
# What a Windows that does not answer shows.
SCREEN = Path("windows-screen.png").resolve()
PING = "ping -q -c 100 -i 0.1 {}"
SECONDS = int(os.environ.get("BENCH_SECONDS", "10"))
# name: what fio is asked. Direct: the memory of the measured system does not count.
# What is written has to reach the disk every 64 writes: the VMs write through the memory of
# the computer, which would answer long before.
JOBS = {
    "read_1m": "--rw=read --bs=1M --iodepth=8",
    "write_1m": "--rw=write --bs=1M --iodepth=8 --fsync=64",
    "randread_4k": "--rw=randread --bs=4k --iodepth=32",
    "randwrite_4k": "--rw=randwrite --bs=4k --iodepth=32 --fsync=64",
    "randread_4k_alone": "--rw=randread --bs=4k --iodepth=1",
}


def fio_options(job: str, file: str, engine: str) -> str:
    return (
        f"--name=a --filename={file} --size={SIZE} --direct=1 --ioengine={engine}"
        f" --time_based --runtime={SECONDS} --ramp_time=2"
        f" --output-format=json {JOBS[job]}"
    )


def read_fio(said: str) -> dict[str, float]:
    job = json.loads(said[said.index("{") : said.rindex("}") + 1])["jobs"][0]
    side = max((job["read"], job["write"]), key=lambda s: s["iops"])
    return {
        "mb_s": round(side["bw_bytes"] / 1e6, 1),
        "iops": round(side["iops"]),
        "latency_us": round(side["clat_ns"]["mean"] / 1000, 1),
    }


def read_ping(said: str) -> float | None:
    found = re.search(r"= [\d.]+/([\d.]+)/[\d.]+/[\d.]+ ms", said)
    return float(found[1]) if found else None


def read_7z(said: str) -> int:
    """The total score, in MIPS: the last figure of the line Tot."""
    return int(re.findall(r"^Tot:.*?(\d+)\s*$", said, re.MULTILINE)[-1])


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
            time.sleep(0.2)
            task = self.ask("GET", f"/tasks/{task['id']}")
        if task["state"] != "done":
            raise SystemExit(f"{path}: {task}")
        return dict(task["result"])

    def serial(self, uuid: str) -> Any:
        return connect(
            f"ws://{self._where}/api/vms/{uuid}/serial",
            origin=f"http://{self._where}",  # type: ignore[arg-type]
            subprotocols=["binary", f"kvmstudio.{self._token}"],  # type: ignore[list-item]
            max_queue=None,  # full, it would no longer hear the server, and hang up
        )


class Guest:
    """A small Linux running from its CD, reached through its serial port."""

    def __init__(self, server: Server, uuid: str) -> None:
        self._server, self.uuid = server, uuid
        self._line = server.serial(uuid)
        self._login(600)
        self._line.send(b"root\n")
        self._heard(b"# ", 60)
        self.run("stty -echo cols 500; dmesg -n 1")
        self.run("ip link set eth0 up; udhcpc -n -q -i eth0")
        packages = "fio 7zip iperf3 iputils-ping"
        said = self.run(
            f"apk add -q --no-cache -X {MIRROR}/main -X {MIRROR}/community {packages}; which fio 7z"
        )
        if "bin/fio" not in said or "bin/7z" not in said:
            raise SystemExit(f"the tools cannot be installed in the guest: {said}")
        self.address = re.findall(r"inet ([\d.]+)", self.run("ip -4 addr show eth0"))[0]

    def _login(self, seconds: float) -> None:
        """The prompt may have come before anyone listened: a new line brings it again."""
        end = time.monotonic() + seconds
        while True:
            try:
                self._heard(b"login:", 5)
                return
            except TimeoutError:
                if time.monotonic() > end:
                    raise
                self._line.send(b"\n")

    def back(self) -> None:
        """Another QEMU has the memory of the guest: its session goes on."""
        self._line.close()
        self._line = self._server.serial(self.uuid)
        self._line.send(b"\n")
        self._heard(b"# ", 60)

    def _heard(self, text: bytes, seconds: float) -> bytes:
        heard, deadline = b"", time.monotonic() + seconds
        while text not in heard:
            said = self._line.recv(timeout=max(0.1, deadline - time.monotonic()))
            heard += said if isinstance(said, bytes) else said.encode()
        return heard

    def run(self, command: str, seconds: float = 180) -> str:
        self._line.send(f"{command}; echo EN''D\n".encode())
        said = self._heard(b"END", seconds).decode(errors="replace")
        return said[: said.rindex("END")].replace("\r", "")


def program(command: str, *arguments: str) -> str:
    done = subprocess.run(  # noqa: S603
        [command, *arguments], capture_output=True, text=True, check=True, timeout=300
    )
    return done.stdout


def of_the_computer(folder: Path, fio: str, sevenzip: str) -> dict[str, Any]:
    engine = "windowsaio" if sys.platform == "win32" else "libaio"
    disk: dict[str, Any] = {}
    for job in JOBS:
        # From its own folder: the colon of a Windows path means something to fio.
        os.chdir(folder)
        disk[job] = read_fio(program(fio, *fio_options(job, "bench.tmp", engine).split()))
        print("computer", job, disk[job], flush=True)
    (folder / "bench.tmp").unlink()
    cpu = {n: read_7z(program(sevenzip, "b", f"-mmt{n}")) for n in (1, VCPUS)}
    print("computer cpu", cpu, flush=True)
    return {"disk": disk, "cpu_mips": cpu}


def processor_seconds(uuid: str) -> float:
    """What the QEMU of a VM has used of the processors since it started."""
    if sys.platform == "win32":
        asked = (
            f"(Get-CimInstance Win32_Process -Filter \"Name like 'qemu%' and CommandLine like"
            f" '%{uuid}%'\" | ForEach-Object {{ $_.KernelModeTime + $_.UserModeTime }}"
            " | Measure-Object -Maximum).Maximum"
        )
        return float(program("powershell", "-NoProfile", "-Command", asked)) / 1e7
    for folder in Path("/proc").glob("[0-9]*"):
        try:
            command = (folder / "cmdline").read_bytes()
            if b"qemu" in command.split(b"\0")[0] and uuid.encode() in command:
                fields = (folder / "stat").read_text().rpartition(")")[2].split()
                return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
        except OSError:
            continue
    raise SystemExit(f"no QEMU for {uuid}")


def memory_snapshot(server: Server, uuid: str) -> dict[str, float] | None:
    """Seconds to keep a running VM with its memory, and to go back to it."""
    if server.ask("GET", f"/vms/{uuid}/snapshots/limits")["raw_nvram"]:
        return None  # the UEFI of this distribution allows no snapshot, see LIMITATIONS.md
    start = time.monotonic()
    server.task("POST", f"/vms/{uuid}/snapshots", {"name": "bench", "memory": True})
    kept = time.monotonic()
    server.ask("POST", f"/vms/{uuid}/snapshots/bench/revert")
    return {"take_s": round(kept - start, 1), "revert_s": round(time.monotonic() - kept, 1)}


# As the assistant proposes it: SATA disk and e1000e card, which Windows knows by itself.
WINDOWS = {
    "name": "bench-windows", "memory_mib": 4096, "vcpus": VCPUS, "disk_gib": 40,
    "network": NETWORK, "user": "bench", "password": secrets.token_urlsafe(12) + "aA1!",
    "region": "en-US",
}  # fmt: skip
PREPARE = f"""$ErrorActionPreference = 'Stop'; $ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = 'Tls12'
foreach ($from in '{FIO}', '{SEVENZIP}') {{
    $to = "C:\\" + ($from -split '/')[-1]
    Invoke-WebRequest $from -OutFile $to -UseBasicParsing
    Start-Process msiexec "/i $to /qn /norestart" -Wait
}}
netsh advfirewall firewall add rule name=ping protocol=icmpv4:8,any dir=in action=allow | Out-Null
(Get-NetIPAddress -AddressFamily IPv4 | Where-Object IPAddress -notlike '127.*').IPAddress
"""


class WindowsGuest:
    """Reached through its guest agent, by the scripts of KVM Studio."""

    def __init__(self, server: Server, uuid: str) -> None:
        self._server, self.uuid = server, uuid

    def run(self, text: str) -> str:
        script = {"name": "bench", "language": "powershell", "body": text}
        known = self._server.ask("POST", "/scripts", script)["id"]
        try:
            target = {"target": {"where": "local", "vm": self.uuid}}
            result = self._server.task("POST", f"/scripts/{known}/run", target)
        finally:
            self._server.ask("DELETE", f"/scripts/{known}")
        return str(result["output"])

    def wait(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while True:
            try:
                if "ready" in self.run("'ready'"):
                    return
            except SystemExit as exc:
                # A defect of KVM Studio does not go away by waiting.
                if time.monotonic() > end or "'task.failed'" in str(exc):
                    if sys.platform != "win32":
                        screen = ("screenshot", self.uuid, str(SCREEN))
                        program("virsh", "-c", "qemu:///system", *screen)
                    raise
            time.sleep(10)


def of_windows(server: Server, uuid: str, other: Guest) -> dict[str, Any]:
    start = time.monotonic()
    guest = WindowsGuest(server, uuid)
    guest.wait(3600)
    print("windows installed, minutes", round((time.monotonic() - start) / 60), flush=True)
    address = guest.run(PREPARE).split()[-1]
    time.sleep(180)  # what it does at its first start
    seven = "& 'C:\\Program Files\\7-Zip\\7z.exe' b -mmt{}"
    cpu = {n: read_7z(guest.run(seven.format(n))) for n in (1, VCPUS)}
    print("windows cpu", cpu, flush=True)
    before = processor_seconds(uuid)
    time.sleep(60)
    at_rest = round((processor_seconds(uuid) - before) / 60 * 100, 2)
    ping = read_ping(other.run(PING.format(address)))
    guest.run("Set-Content C:\\mark.txt kept")
    snapshot = memory_snapshot(server, uuid)
    guest.wait(120)
    if "kept" not in guest.run("Get-Content C:\\mark.txt; (Get-Date).ToString()"):
        raise SystemExit("Windows did not come back from its snapshot")
    print("windows at rest, ping, snapshot", at_rest, ping, snapshot, flush=True)
    disk = {}
    for job in JOBS:
        options = fio_options(job, "bench.tmp", "windowsaio")
        disk[job] = read_fio(guest.run(f"cd C:\\; & 'C:\\Program Files\\fio\\fio.exe' {options}"))
        print("windows", job, disk[job], flush=True)
    return {
        "disk": disk,
        "cpu_mips": cpu,
        "at_rest_percent_of_a_cpu": at_rest,
        "network": {"ping_other_vm_ms": ping},
        "snapshot": snapshot,
    }


def of_the_guests(server: Server, image: Path, windows_iso: Path | None) -> dict[str, Any]:
    """Two Linux VMs, or a Windows Server that one of them pings."""
    made: list[str] = []
    try:
        for name in ("bench-1", "bench-2") if windows_iso is None else ("bench-1",):
            vm = {
                "name": name, "profile": "firewall", "disk_gib": 4, "memory_mib": 1024,
                "vcpus": VCPUS, "uefi": True, "tpm": False, "iso": str(image),
                "disk_bus": "virtio", "nics": [{"network": NETWORK, "model": "virtio"}],
            }  # fmt: skip
            made.append(server.ask("POST", "/vms", vm)["uuid"])
            server.ask("POST", f"/vms/{made[-1]}/power/start")
        one = Guest(server, made[0])
        if windows_iso is not None:
            media = server.ask("GET", "/easy-install/media?iso=" + quote(str(windows_iso)))
            # The one the window of Easy Install proposes.
            edition = next(e for e in media["editions"] if EDITION in e["name"])
            print(edition["name"], flush=True)
            if not media["guest_tools"]:
                raise SystemExit("no guest tools for Windows: its agent would never answer")
            vm = {**WINDOWS, "iso": str(windows_iso), "edition": edition["index"]}
            made.append(server.ask("POST", "/easy-install", vm)["uuid"])
            return {"windows": of_windows(server, made[-1], one)}
        two = Guest(server, made[1])
        # Written once: the first write to a new disk also makes its file grow.
        one.run(
            f"dd if=/dev/urandom of=/dev/vda bs=1M count={int(SIZE[:-1]) * 1024} oflag=direct", 600
        )
        disk = {}
        for job in JOBS:
            disk[job] = read_fio(one.run(f"fio {fio_options(job, '/dev/vda', 'libaio')}", 600))
            print("guest", job, disk[job], flush=True)
        cpu = {n: read_7z(one.run(f"7z b -mmt{n}", 300)) for n in (1, VCPUS)}
        print("guest cpu", cpu, flush=True)
        before = processor_seconds(two.uuid)
        time.sleep(30)
        at_rest = round((processor_seconds(two.uuid) - before) / 30 * 100, 2)
        print("guest at rest, percent of one CPU", at_rest, flush=True)
        gateway = re.findall(r"default via ([\d.]+)", one.run("ip route"))[0]
        network: dict[str, Any] = {}
        for to, address in (("computer", gateway), ("other_vm", two.address)):
            network[f"ping_{to}_ms"] = read_ping(one.run(PING.format(address)))
        two.run("iperf3 -s -D; sleep 2")
        for _ in range(3):
            said = one.run(f"iperf3 -c {two.address} -t {SECONDS} -O 1 -J")
            report = json.loads(said[said.index("{") : said.rindex("}") + 1])
            if not report.get("error"):
                break
            print("iperf3:", report["error"], network, flush=True)
            time.sleep(5)
        else:
            raise SystemExit("iperf3 does not reach the other VM")
        received = report["end"]["sum_received"]["bits_per_second"]
        network["other_vm_gbit_s"] = round(received / 1e9, 2)
        print("guest network", network, flush=True)
        linux = {
            "disk": disk,
            "cpu_mips": cpu,
            "at_rest_percent_of_a_cpu": at_rest,
            "network": network,
            "snapshot": memory_snapshot(server, one.uuid),
        }
        if linux["snapshot"]:
            one.back()
        print("guest snapshot", linux["snapshot"], flush=True)
        return {"linux": linux}
    finally:
        for uuid in made:
            # The reason of a stop halfway comes first, before what cannot be deleted.
            for method, path in (
                ("POST", "power/poweroff"),
                ("DELETE", "snapshots/bench"),
                ("DELETE", "?files=true"),
            ):
                with contextlib.suppress(SystemExit):
                    server.ask(method, f"/vms/{uuid}/{path}".replace("/?", "?"))


def main() -> None:
    options = argparse.ArgumentParser(description="Measure VMs next to their computer")
    options.add_argument("--folder", type=Path, required=True, help="an empty folder, on the disk")
    options.add_argument("--fio", default="fio")
    options.add_argument("--sevenzip", default="7z")
    options.add_argument("--iso", type=Path, help="Alpine virt, when already there")
    options.add_argument("--windows-iso", type=Path, help="measure this Windows Server instead")
    options.add_argument("--virtio-iso", type=Path, help="virtio-win.iso, with --windows-iso")
    given = options.parse_args()
    folder = given.folder.expanduser().resolve()
    images = folder / "ISO"
    images.mkdir(parents=True)
    image = images / Path(ALPINE).name
    if given.iso:
        shutil.copy(given.iso, image)
    else:
        urllib.request.urlretrieve(ALPINE, image)
    windows_iso = None
    if given.windows_iso:
        windows_iso = images / "windows-server.iso"
        given.windows_iso.rename(windows_iso)
    virtio_iso = None
    if given.virtio_iso:
        # KVM Studio only takes it from a library.
        virtio_iso = images / "virtio-win.iso"
        given.virtio_iso.rename(virtio_iso)
    found: dict[str, Any] = {
        "kvm_studio": __version__,
        "system": platform.platform(),
        "threads": os.cpu_count(),
        "computer": of_the_computer(folder, given.fio, given.sevenzip),
    }
    token = new_token()
    backend = BackendProcess(folder / "config.toml", "desktop", token)
    server = Server(backend.start(timeout=120), token)
    try:
        library = {"name": "ISO", "path": str(images), "recursive": False}
        server.ask("POST", "/preferences/iso-libraries", library)
        preferences = server.ask("GET", "/preferences")["config"]
        preferences["storage"]["vm_default_location"] = str(folder)
        if virtio_iso:
            preferences["defaults"]["virtio_win_iso"] = str(virtio_iso)
        server.ask("PUT", "/preferences", preferences)
        if not any(n["name"] == NETWORK for n in server.ask("GET", "/networks")):
            print(server.ask("POST", "/setup/networks"), flush=True)
        found["guests"] = of_the_guests(server, image, windows_iso)
    finally:
        backend.stop()
    print(json.dumps(found, indent=1))


if __name__ == "__main__":
    main()
