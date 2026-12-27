"""Commands and files inside a VM of an ESXi server, through the tools of its guest.

The server asks for an account of the guest itself at every call: it comes
with the request, stays in memory for the run, and is written nowhere.
"""

from __future__ import annotations

import contextlib
import shlex
import subprocess
import time
import xml.etree.ElementTree as ET
from collections.abc import Iterator, Sequence
from urllib.parse import urlsplit

from ..errors import ApiException
from ..pve.vms import RemoteVm
from ..services.guest_files import patience
from .client import EsxiClient, Fault, Ref, el, ref, text
from .vms import vm_ref

MANAGER: Ref = ("GuestOperationsManager", "ha-guest-operations-manager")
# The server does one thing at a time in a guest: how long another one is waited for.
_BUSY_S = 60.0
_POLL_S = 0.5
_FAULTS = {
    "InvalidGuestLogin": (403, "guest.login_failed"),
    "GuestPermissionDenied": (403, "guest.login_denied"),
    "GuestOperationsUnavailable": (409, "guest.no_tools"),
    "InvalidPowerState": (409, "guest.no_tools"),
    "InvalidState": (409, "guest.busy"),
    "CannotAccessFile": (403, "guest.login_denied"),
    "FileNotFound": (404, "guest.no_file"),
    # Of a file sent to a folder that is not there.
    "InvalidArgument": (404, "guest.no_file"),
}
# What a session closed or locked answers, to an account that is right.
_NO_DESKTOP = ("GuestPermissionDenied", "GuestOperationsUnavailable")


class ToolsGuest:
    """The same calls as the QEMU agent offers, for an account of the guest."""

    goes_on = False

    def __init__(self, client: EsxiClient, vm: RemoteVm, user: str, password: str) -> None:
        self._client, self.vm = client, vm
        # Windows only: in the session on the screen, and not apart from it.
        self.on_desktop = False
        self._user, self._password = user, password
        found = client.get(MANAGER, "processManager", "fileManager")
        if len(found) != 2:
            raise ApiException(409, "guest.no_tools", "no guest operations")
        self._processes: Ref = ("GuestProcessManager", found["processManager"].text or "")
        self._files: Ref = ("GuestFileManager", found["fileManager"].text or "")

    def _call(self, method: str, manager: Ref, *args: ET.Element | None) -> ET.Element:
        account = el(
            "auth",
            el("interactiveSession", self.on_desktop),
            el("username", self._user),
            el("password", self._password),
            kind="NamePasswordAuthentication",
        )
        end = time.monotonic() + _BUSY_S
        while True:
            try:
                return self._client.call(
                    method, manager, ref("vm", vm_ref(self.vm)), account, *args
                )
            except Fault as exc:
                if exc.name == "InvalidState" and time.monotonic() < end:
                    time.sleep(_POLL_S)
                    continue
                if exc.name not in _FAULTS:
                    raise
                status, code = _FAULTS[exc.name]
                if self.on_desktop and exc.name in _NO_DESKTOP:
                    status, code = 409, "guest.no_session"
                raise ApiException(status, code, exc.detail) from exc

    def _path_of(self, url: str) -> str:
        """The server names itself "*" in the address it gives: only its path is used."""
        parts = urlsplit(url)
        return f"{parts.path}?{parts.query}"

    def exists(self, path: str) -> bool:
        try:
            self._call("ListFilesInGuest", self._files, el("filePath", path))
        except ApiException as exc:
            if exc.code == "guest.no_file":
                return False
            raise
        return True

    def read(self, path: str, at: int = 0) -> Iterator[bytes]:
        answer = self._call("InitiateFileTransferFromGuest", self._files, el("guestFilePath", path))
        yield from self._client.fetch(self._path_of(text(answer, "returnval/url")), at)

    def write(
        self, path: str, blocks: Iterator[bytes], at: int = 0, size: int | None = None
    ) -> None:
        """A script is for the account alone; a file has the rights of any new one."""
        if at:
            raise ApiException(409, "guest.agent_refused", "a file is sent whole")
        mode = 0o600 if size is None else 0o644
        if size is None:
            data = b"".join(blocks)
            blocks, size = iter([data]), len(data)
        kind = "GuestPosixFileAttributes" if path.startswith("/") else "GuestWindowsFileAttributes"
        rights = el("permissions", mode) if path.startswith("/") else None
        answer = self._call(
            "InitiateFileTransferToGuest",
            self._files,
            el("guestFilePath", path),
            el("fileAttributes", rights, kind=kind),
            el("fileSize", size),
            el("overwrite", True),
        )
        self._client.send(self._path_of(text(answer, "returnval")), blocks, size)

    @contextlib.contextmanager
    def temporary(self) -> Iterator[str]:
        """A file of the guest that only the account reads, gone at the end."""
        made = self._call(
            "CreateTemporaryFileInGuest",
            self._files,
            el("prefix", "kvm-studio-"),
            el("suffix", ".tmp"),
        )
        path = text(made, "returnval")
        try:
            yield path
        finally:
            with contextlib.suppress(ApiException):
                self._call("DeleteFileInGuest", self._files, el("filePath", path))

    def run(self, command: Sequence[str]) -> tuple[int, str]:
        """Its exit code and what it wrote, which goes through a file of the guest."""
        windows = not command[0].startswith("/")
        with self.temporary() as out:
            if windows:
                program = "C:\\Windows\\System32\\cmd.exe"
                line = f'/s /c "{subprocess.list2cmdline(command)} > "{out}" 2>nul"'
            else:
                program = "/bin/sh"
                redirected = f"{shlex.join(command)} > {shlex.quote(out)} 2> /dev/null"
                line = f"-c {shlex.quote(redirected)}"
            spec = el(
                "spec",
                el("programPath", program),
                el("arguments", line),
                kind="GuestProgramSpec",
            )
            started = self._call("StartProgramInGuest", self._processes, spec)
            code = self._wait(text(started, "returnval"))
            return code, b"".join(self.read(out)).decode("utf-8", errors="replace")

    def _wait(self, pid: str) -> int:
        for _ in patience():
            answer = self._call("ListProcessesInGuest", self._processes, el("pids", pid))
            code = text(answer, "returnval/exitCode")
            if code:
                return int(code)
        raise ApiException(504, "guest.agent_refused", "the guest does not answer")
