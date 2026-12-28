"""The guest agent of a running VM: one JSON object per line, on its own socket."""

from __future__ import annotations

import json
import secrets
from pathlib import Path
from typing import Any

from . import local_socket

TIMEOUT = 2.0


class AgentError(Exception):
    """No agent answers, or it refused."""


class AgentRefused(AgentError):
    """The agent answered no."""


def ask(
    channel: Path,
    command: str,
    /,  # commands of the agent have a "path" of their own
    *,
    answer: bool = True,
    timeout: float = TIMEOUT,
    **arguments: Any,
) -> Any:
    """Run a command of the agent; AgentError when the guest has none."""
    try:
        with local_socket.connect(channel, timeout=TIMEOUT) as sock, sock.makefile("rb") as replies:
            # The agent may still send the end of a reply nobody waited for.
            token = secrets.randbelow(2**31)
            sock.sendall(_line("guest-sync", {"id": token}))
            while json.loads(replies.readline() or b"null").get("return") != token:
                pass
            sock.settimeout(timeout)
            sock.sendall(_line(command, arguments))
            if not answer:
                return None
            reply = json.loads(replies.readline() or b"null")
    except (OSError, ValueError, AttributeError) as exc:
        raise AgentError(str(exc)) from exc
    if not isinstance(reply, dict) or "return" not in reply:
        error = reply.get("error") if isinstance(reply, dict) else None
        raise AgentRefused(str(error.get("desc") if isinstance(error, dict) else reply))
    return reply["return"]


def _line(command: str, arguments: dict[str, Any]) -> bytes:
    return json.dumps({"execute": command, "arguments": arguments}).encode() + b"\n"
