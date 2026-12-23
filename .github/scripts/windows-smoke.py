"""Use the installed Windows version as a person would: check the computer, open
the window, then create a VM through the server, start it, look at its screen
and delete it. Run by the Python of the installation:

    "C:\\Program Files\\KVM Studio\\python\\python.exe" windows-smoke.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from websockets.sync.client import connect

from kvmstudio.auth.token import new_token
from kvmstudio.shell.backend_process import BackendProcess

BOOT_SECONDS = 25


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

    def screen(self, uuid: str) -> bytes:
        """What the console of the page receives first."""
        with connect(
            f"ws://{self._where}/api/vms/{uuid}/console",
            origin=f"http://{self._where}",  # type: ignore[arg-type]
            subprotocols=["binary", f"kvmstudio.{self._token}"],  # type: ignore[list-item]
        ) as socket:
            said = socket.recv(timeout=60)
            return said if isinstance(said, bytes) else said.encode()


def step(text: str) -> None:
    print(f"== {text}", flush=True)


def window(config: Path) -> None:
    """The window opens, shows the page and closes by itself."""
    said = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "kvmstudio", "--config", str(config)],
        env={**os.environ, "KVMSTUDIO_SMOKE_SECONDS": "3"},
        capture_output=True,
        text=True,
        timeout=180,
    )
    print(said.stdout, said.stderr)
    if said.returncode or "SMOKE loaded" not in said.stdout:
        raise SystemExit(f"the window did not open ({said.returncode})")


def virtual_machine(server: Server, folder: Path) -> None:
    print(json.dumps(server.ask("GET", "/setup"), indent=1))
    preferences = server.ask("GET", "/preferences")["config"]
    preferences["storage"]["vm_default_location"] = str(folder)
    server.ask("PUT", "/preferences", preferences)
    step(f"networks: {server.ask('POST', '/setup/networks')}")
    vm = {
        "name": "smoke test", "profile": "linux", "disk_gib": 4, "disk_bus": "virtio",
        "memory_mib": 512, "vcpus": 2, "uefi": True, "start": True,
        "nics": [{"network": "kvmnet8", "model": "virtio"}],
    }  # fmt: skip
    uuid = server.ask("POST", "/vms", vm)["uuid"]
    step(f"created {uuid}")
    print(server.screen(uuid))
    time.sleep(BOOT_SECONDS)
    state = next(v for v in server.ask("GET", "/vms") if v["uuid"] == uuid)["state"]
    if state != "running":
        raise SystemExit(f"the VM is {state} after {BOOT_SECONDS} s")
    server.ask("POST", f"/vms/{uuid}/power/poweroff")
    step("ran and stopped")
    disk = folder / "KVM-Studio" / "VM" / "smoke test"
    if not any(disk.glob("*.qcow2")):
        raise SystemExit(f"no disk in {disk}")
    server.ask("DELETE", f"/vms/{uuid}?files=true")
    if disk.exists() or server.ask("GET", "/vms"):
        raise SystemExit("the VM is still there")
    step("deleted")


def main() -> None:
    # The profile of an account whose name has an accent and a space.
    folder = Path(tempfile.mkdtemp(prefix="Rémi Été "))
    os.environ["LOCALAPPDATA"] = os.environ["APPDATA"] = str(folder)
    config = folder / "config.toml"
    step("window")
    window(config)
    token = new_token()
    backend = BackendProcess(config, "desktop", token)
    step("server")
    port = backend.start(timeout=120)
    try:
        virtual_machine(Server(port, token), folder)
    finally:
        backend.stop()
    step("done")


if __name__ == "__main__":
    main()
