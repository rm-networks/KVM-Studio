"""Files of a remote VM, through the guest agent calls of the API of its server.

The API reads by blocks but only writes whole files of a few kilobytes: a
file is sent in pieces a small command of the guest puts at their place.

The server passes other letters than those of ASCII to the agent in a way
that hangs it until the guest restarts: such names only ever travel encoded.
"""

from __future__ import annotations

import base64
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from ..errors import ApiException
from ..services.guest_files import PIECE, Guest, patience, powershell, powershell_text, refusal
from .client import PveClient
from .vms import RemoteVm, path_of

# The server reads by this much and sticks the base64 of each part together,
# padding included: asking for more gives something that cannot be decoded.
READ_BLOCK = 1024 * 1024
# Pieces sent at once: each one is a command started in the guest.
AT_ONCE = 6

_LINUX = 'base64 -d | dd of="$1" bs=49152 seek="$2" conv=notrunc status=none'
# Runs the script given first, with the arguments that follow it decoded.
_ENCODED = (
    's=$1; shift; n=$#; while [ "$n" -gt 0 ]; do'
    ' a=$(printf %s "$1" | base64 -d; printf x); shift; set -- "$@" "${a%x}"; n=$((n - 1));'
    ' done; eval "$s"'
)
_WINDOWS = (
    "& { param($p, $n) $ErrorActionPreference = 'Stop';"
    " $b = [Convert]::FromBase64String([Console]::In.ReadToEnd());"
    " $f = [IO.File]::Open($p, 'OpenOrCreate', 'Write', 'ReadWrite');"
    " try { $null = $f.Seek([int64]$n * 49152, 'Begin'); $f.Write($b, 0, $b.Length) }"
    " finally { $f.Close() } }"
)


class RemoteFiles:
    """The files of the guest of a VM of a server."""

    goes_on = True

    def __init__(self, client: PveClient, vm: RemoteVm) -> None:
        self._client = client
        self._base = f"{path_of(vm)}/agent"

    def _call(self, method: str, command: str, params: dict[str, Any]) -> Any:
        if not str(params).isascii():
            raise ApiException(409, "guest.agent_refused", "a name was not encoded")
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

    def query(self, command: str) -> Any:
        """A question to the agent, "guest-" left out."""
        return self._call("GET", command, {})["result"]

    def _read(self, path: str, offset: int, count: int) -> tuple[bytes, bool]:
        answer = self._call(
            "GET", "file-read", {"file": path, "offset": offset, "count": count, "decode": 0}
        )
        return base64.b64decode(answer["content"], validate=True), bool(answer.get("truncated"))

    def exists(self, path: str) -> bool:
        if not path.isascii():
            guest = Guest(self, windows=not path.startswith("/"))
            if not guest.runs:  # nothing else can carry this name
                raise ApiException(409, "guest.files_disabled", "guest-exec")
            return guest.exists(path)
        try:
            self._read(path, 0, 1)
        except ApiException as exc:
            if exc.code == "guest.no_file":
                return False
            raise
        return True

    def read(self, path: str, at: int = 0) -> Iterator[bytes]:
        if not path.isascii():
            guest = Guest(self, windows=not path.startswith("/"))
            alias = guest.make_alias(path)
            try:
                yield from self.read(alias, at)
            finally:
                guest.remove(alias)
            return
        offset, more = at, True
        while more:
            block, more = self._read(path, offset, READ_BLOCK)
            offset += len(block)
            if not block:
                return
            yield block

    def write(
        self, path: str, blocks: Iterator[bytes], at: int = 0, size: int | None = None
    ) -> None:
        if at:
            pass  # what is there stays
        elif path.isascii():
            self._call("POST", "file-write", {"file": path, "content": ""})  # emptied, or made
        else:
            Guest(self, windows=not path.startswith("/")).empty(path)
        number = at // PIECE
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
            command = powershell(f"{_WINDOWS} {powershell_text(path)} {place}")
        code, said = self._run(command, piece)
        if code:
            raise ApiException(409, "guest.agent_refused", said or f"exit code {code}")

    def run(self, command: Sequence[str]) -> tuple[int, str]:
        return self._run(list(command))

    def _run(self, command: list[str], given: bytes | None = None) -> tuple[int, str]:
        """Its exit code, and what it wrote: its errors when it failed."""
        if command[0] == "/bin/sh" and not "".join(command).isascii():
            script, name, *arguments = command[2:]
            encoded = [base64.b64encode(a.encode()).decode() for a in arguments]
            command = ["/bin/sh", "-c", _ENCODED, name, script, *encoded]
        params: dict[str, Any] = {"command": command}
        if given is not None:
            params["input-data"] = base64.b64encode(given).decode()
        pid = self._call("POST", "exec", params)["pid"]
        for _ in patience():
            state = self._call("GET", "exec-status", {"pid": pid})
            if state.get("exited"):
                code = int(state.get("exitcode") or 0)
                return code, str(state.get("err-data" if code else "out-data") or "")
        raise ApiException(504, "guest.agent_refused", f"{command[0]}: the guest does not answer")
