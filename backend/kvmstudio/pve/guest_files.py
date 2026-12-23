"""Files of a remote VM, through the guest agent calls of the API of its server.

The API reads by blocks but only writes whole files of a few kilobytes: a
file is sent in pieces a small command of the guest puts at their place.
"""

from __future__ import annotations

import base64
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from ..errors import ApiException
from ..services.guest_files import PIECE, refusal
from .client import PveClient
from .vms import RemoteVm, path_of

# The server reads by this much and sticks the base64 of each part together,
# padding included: asking for more gives something that cannot be decoded.
READ_BLOCK = 1024 * 1024
# Pieces sent at once: each one is a command started in the guest.
AT_ONCE = 6
COMMAND_TIMEOUT = 60.0

_LINUX = 'base64 -d | dd of="$1" bs=49152 seek="$2" conv=notrunc status=none'
_WINDOWS = (
    "& { param($p, $n) $ErrorActionPreference = 'Stop';"
    " $b = [Convert]::FromBase64String([Console]::In.ReadToEnd());"
    " $f = [IO.File]::Open($p, 'OpenOrCreate', 'Write', 'ReadWrite');"
    " try { $null = $f.Seek([int64]$n * 49152, 'Begin'); $f.Write($b, 0, $b.Length) }"
    " finally { $f.Close() } }"
)


class RemoteFiles:
    """The files of the guest of a VM of a server."""

    def __init__(self, client: PveClient, vm: RemoteVm) -> None:
        self._client = client
        self._base = f"{path_of(vm)}/agent"

    def _call(self, method: str, command: str, params: dict[str, Any]) -> Any:
        try:
            if method == "GET":
                return self._client.get(f"{self._base}/{command}", **params)
            return self._client.post(f"{self._base}/{command}", params)
        except ApiException as exc:
            if exc.code != "pve.refused":
                raise
            text = exc.detail.lower()
            if "agent is not running" in text or "no qemu guest agent" in text:
                raise ApiException(409, "guest.no_agent", exc.detail) from exc
            if "property is not defined" in text:
                raise ApiException(409, "pve.too_old_for_files", exc.detail) from exc
            raise refusal(exc.detail) from exc

    def _read(self, path: str, offset: int, count: int) -> tuple[bytes, bool]:
        answer = self._call(
            "GET", "file-read", {"file": path, "offset": offset, "count": count, "decode": 0}
        )
        return base64.b64decode(answer["content"], validate=True), bool(answer.get("truncated"))

    def exists(self, path: str) -> bool:
        try:
            self._read(path, 0, 1)
        except ApiException as exc:
            if exc.code == "guest.no_file":
                return False
            raise
        return True

    def read(self, path: str) -> Iterator[bytes]:
        offset, more = 0, True
        while more:
            block, more = self._read(path, offset, READ_BLOCK)
            offset += len(block)
            if not block:
                return
            yield block

    def write(self, path: str, blocks: Iterator[bytes]) -> None:
        self._call("POST", "file-write", {"file": path, "content": ""})  # emptied, or made
        number = 0
        with ThreadPoolExecutor(AT_ONCE) as pool:
            for block in blocks:
                pieces = [block[at : at + PIECE] for at in range(0, len(block), PIECE)]
                # Each block is over before the next: blocks are whole numbers of pieces.
                places = range(number, number + len(pieces))
                list(pool.map(lambda place, piece: self._put(path, place, piece), places, pieces))
                number += len(pieces)

    def _put(self, path: str, place: int, piece: bytes) -> None:
        if path.startswith("/"):
            command = ["/bin/sh", "-c", _LINUX, "sh", path, str(place)]
        else:
            quoted = path.replace("'", "''")
            script = f"{_WINDOWS} '{quoted}' {place}"
            encoded = base64.b64encode(script.encode("utf-16-le")).decode()
            command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand"]
            command.append(encoded)
        params = {"command": command, "input-data": base64.b64encode(piece).decode()}
        pid = self._call("POST", "exec", params)["pid"]
        deadline = time.monotonic() + COMMAND_TIMEOUT
        while time.monotonic() < deadline:
            state = self._call("GET", "exec-status", {"pid": pid})
            if state.get("exited"):
                if state.get("exitcode") != 0:
                    detail = str(state.get("err-data") or f"exit code {state.get('exitcode')}")
                    raise ApiException(409, "guest.agent_refused", detail)
                return
            time.sleep(0.05)
        raise ApiException(504, "guest.agent_refused", f"{path}: the guest does not answer")
