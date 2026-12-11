"""Client of kvmstudio-helper, the only component running as root.

The helper identifies this process by its kernel credentials and asks polkit,
which shows the authentication dialog on the desktop: a call can take as long
as the user needs to type a password.
"""

from __future__ import annotations

import json
import os
import socket
from typing import Any

from .. import errors as e

DEFAULT_SOCKET = "/run/kvmstudio-helper.sock"
# A little more than the helper gives polkit (300 s).
TIMEOUT = 330

_KINDS: dict[str, type[e.BackendError]] = {
    "not_authorized": e.Denied,
    "path_not_allowed": e.Denied,
    "not_allowed": e.Denied,
    "not_owner": e.Denied,
    "system_folder": e.Denied,
    "not_a_folder": e.Invalid,
    "not_found": e.NotFound,
    "not_declared": e.NotFound,
    "admin_library": e.Conflict,
    "path_changed": e.Conflict,
    "failed": e.Failed,
}


def socket_path() -> str:
    return os.environ.get("KVMSTUDIO_HELPER_SOCKET", DEFAULT_SOCKET)


def call(op: str, params: dict[str, Any]) -> dict[str, Any]:
    path = socket_path()
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(TIMEOUT)
            sock.connect(path)
            sock.sendall(json.dumps({"op": op, "params": params}).encode() + b"\n")
            line = sock.makefile("rb").readline()
    except (FileNotFoundError, ConnectionRefusedError):
        raise e.Unavailable("helper.unavailable", f"no helper listening on {path}") from None
    except OSError as exc:
        raise e.Unavailable("helper.unavailable", str(exc)) from None
    try:
        answer = json.loads(line)
    except ValueError:
        raise e.Malformed("helper.bad_answer", "the helper sent an invalid answer") from None
    if not answer.get("ok"):
        error = str(answer.get("error", "failed"))
        kind = _KINDS.get(error, e.Rejected)
        raise kind(f"helper.{error}", str(answer.get("message")))
    result: dict[str, Any] = answer.get("result", {})
    return result
