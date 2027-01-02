"""What a person reads when something fails."""

from __future__ import annotations

import ast
import errno
import json
import re
from pathlib import Path
from typing import Any

import libvirt
import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from kvmstudio.backend.common.causes import failure
from kvmstudio.backend.linux.errors import translate
from kvmstudio.services.activity import Activity, Entry

from .helpers import AUTH

ROOT = Path(__file__).parents[2]
CODE = re.compile(r"[a-z]+\.[a-z0-9_]+")
RAISERS = {
    "ApiException", "Conflict", "Denied", "Failed", "Invalid", "Malformed", "NotFound",
    "Rejected", "TimedOut", "Unavailable", "Unsupported",
}  # fmt: skip
STORAGE = "Cannot access storage file '/vm/a.qcow2' (as uid:107, gid:107): "


def _raised() -> set[str]:
    codes = set()
    for file in (ROOT / "backend/kvmstudio").rglob("*.py"):
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            name = node.func.attr if isinstance(node.func, ast.Attribute) else ""
            name = node.func.id if isinstance(node.func, ast.Name) else name
            if name in RAISERS:
                for value in node.args[:2]:
                    if isinstance(value, ast.Constant) and isinstance(value.value, str):
                        codes |= {value.value} if CODE.fullmatch(value.value) else set()
    return codes


def test_every_error_has_a_text() -> None:
    texts = json.loads((ROOT / "frontend/src/i18n/en.json").read_text(encoding="utf-8"))["errors"]
    raised = _raised()
    assert len(raised) > 200
    missing = [c for c in raised if c.split(".")[1] not in texts.get(c.split(".")[0], {})]
    assert sorted(missing) == []


class _LibvirtError(libvirt.libvirtError):
    def __init__(self, code: int, domain: int, message: str, number: int = 0) -> None:
        super().__init__(message)
        self.err: Any = (code, domain, message, 2, "", "", "", number, 0)


def test_an_account_without_access_is_told_apart_from_a_stopped_service() -> None:
    # The number, not the message: the system writes that in its own language.
    refused = _LibvirtError(38, 7, "Failed to connect socket to '/run/x': refus", errno.EACCES)
    stopped = _LibvirtError(38, 7, "Failed to connect socket to '/run/x': absent", errno.ENOENT)
    assert translate(refused).code == "libvirt.no_access"
    assert translate(stopped).code == "libvirt.unreachable"


@pytest.mark.parametrize(
    ("code", "domain", "message", "expected"),
    [
        (38, 7, "Failed to connect socket to '/run/x': No such file", "libvirt.unreachable"),
        # The same code, and nothing to do with the service.
        (38, 24, STORAGE + "No such file or directory", "vm.file_missing"),
        (38, 24, STORAGE + "Permission denied", "vm.file_denied"),
        (38, 0, "Cannot get interface MTU on 'rien0': No such device", "net.no_bridge"),
        (38, 0, "Something else: Input/output error", "libvirt.error"),
        (38, 24, "Cannot access storage file '/vm/a.qcow2': Input/output error", "host.disk_error"),
        (38, 24, "Cannot access backing file '/vm/b.qcow2' of storage file '/vm/o.qcow2' (as"
                 " uid:1000, gid:1000): No such file or directory", "vm.parent_missing"),
        (1, 10, 'internal error: process exited while connecting to monitor: qemu: -blockdev {"a"'
                ":1}: qcow2: Image is corrupt; cannot be opened read/write", "vm.disk_damaged"),
        (67, 10, "unsupported configuration: Emulator '/usr/bin/qemu-system-x86_64' does not"
                 " support machine type 'pc-q35-9.9'", "vm.machine_type"),
        (9, 10, "operation failed: guest CPU doesn't match specification: missing features: fma",
                "vm.cpu_missing"),
        (1, 10, "internal error: QEMU unexpectedly closed the monitor (vm='a'): qemu: -vnc"
                " 127.0.0.1:99: Failed to find an available port: Address already in use",
                "host.port_in_use"),
        (67, 10, "unsupported configuration: VFIO PCI device assignment is not supported by the"
                 " host", "vm.no_iommu"),
        (55, 19, "Requested operation is not valid: network 'a' is not active", "net.not_active"),
        (55, 10, "Requested operation is not valid: domain is not running",
                 "libvirt.invalid_state"),
        (9, 10, "operation failed: Unable to find 'efi' firmware that is compatible with the"
                " current configuration", "vm.no_firmware"),
        (1, 10, "QEMU unexpectedly closed the monitor (vm='w'): qemu-system-x86_64: tpm-emulator:"
                 " TPM result for CMD_INIT: 0x101 operation failed", "vm.tpm_refused"),
        (1, 10, "internal error: QEMU unexpectedly closed the monitor (vm='cz'): qemu: cannot set"
                " up guest memory 'pc.ram': Cannot allocate memory", "host.no_memory"),
        (1, 10, 'internal error: qemu: -blockdev {"a":1}: Failed to get "write" lock\n'
                "Is another process using the image [/vm/a.qcow2]?", "vm.file_in_use"),
        (55, 10, "Requested operation is not valid: cannot migrate domain: The vdagent chardev"
                 " doesn't yet support migration", "vm.copy_paste_unsaved"),
        (1, 10, "internal error: qemu: Image is not in qcow2 format", "vm.file_format"),
    ],
)  # fmt: skip
def test_the_cause_libvirt_gives(code: int, domain: int, message: str, expected: str) -> None:
    error = translate(_LibvirtError(code, domain, message))
    assert (error.code, error.detail) == (expected, message)


@pytest.mark.parametrize(
    ("number", "status", "code"),
    [
        (errno.ENOSPC, 409, "host.no_space"),
        (errno.EDQUOT, 409, "host.no_space"),
        (errno.EACCES, 403, "host.denied"),
        (errno.EROFS, 403, "host.read_only"),
        (errno.EIO, 500, "host.disk_error"),
        (errno.ESTALE, 503, "host.share_lost"),
        (errno.ENOTDIR, 500, "host.failed"),
    ],
)
def test_the_system_tells_why(client: TestClient, number: int, status: int, code: str) -> None:
    """ "[Errno 28]" never reaches a person alone."""

    def fails() -> None:
        raise OSError(number, "said by the system", "/vm/a.qcow2")

    client.app.router.routes.insert(0, APIRoute("/api/fails", fails))  # type: ignore[attr-defined]
    answer = client.get("/api/fails", headers=AUTH)
    assert (answer.status_code, answer.json()["error"]["code"]) == (status, code)
    assert "/vm/a.qcow2" in answer.json()["error"]["detail"]


def test_what_nobody_expected_is_logged(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    def fails() -> None:
        raise ZeroDivisionError("a bug")

    client.app.router.routes.insert(0, APIRoute("/api/fails", fails))  # type: ignore[attr-defined]
    quiet = TestClient(client.app, base_url="http://127.0.0.1", raise_server_exceptions=False)
    answer = quiet.get("/api/fails", headers=AUTH)
    assert (answer.status_code, answer.json()["error"]["code"]) == (500, "internal.error")
    assert "a bug" in caplog.text


def test_a_failure_nobody_knows_keeps_its_message() -> None:
    error = failure("QEMU ended with 3")
    assert (error.code, error.detail) == ("libvirt.error", "QEMU ended with 3")


def test_the_log_keeps_the_reason_but_no_secret(tmp_path: Path) -> None:
    log = Activity(tmp_path / "activity.jsonl")
    said = (
        "500 refused: password=hunter2, Authorization: Bearer abc.def and token: xyz\n"
        "storage 'local' is full"
    )
    log.add(Entry(1.0, "vm.copy", error="pve.refused", message=said))
    text = (tmp_path / "activity.jsonl").read_text()
    assert not any(secret in text for secret in ("hunter2", "abc.def", "xyz"))
    assert log.latest(1)[0].message.endswith("storage 'local' is full")


def test_a_log_of_a_former_version_is_read(tmp_path: Path) -> None:
    file = tmp_path / "activity.jsonl"
    file.write_text(
        '{"time": 1, "kind": "vm.copy", "who": "owner", "target": "a", "detail": "",'
        ' "error": "pve.refused"}\n'
    )
    assert Activity(file).latest(1)[0].message == ""
