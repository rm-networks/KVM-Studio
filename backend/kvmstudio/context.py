from __future__ import annotations

import socket
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal, cast

from fastapi import Depends
from starlette.requests import HTTPConnection

from .backend import Backend
from .config import Config

if TYPE_CHECKING:
    from .auth.roles import Sharing
    from .console.serial import SerialOpener

Mode = Literal["desktop", "web"]


@dataclass(slots=True)
class AppContext:
    config: Config
    # The hypervisor, through the common layer.
    backend: Backend
    token: str
    mode: Mode
    open_console: Callable[[Any, str], socket.socket]
    open_serial: SerialOpener
    # Where Preferences are saved; None when the app runs without a file (tests).
    config_path: Path | None = None
    # LAN sharing (share_on_lan); None otherwise.
    sharing: Sharing | None = None
    # Why sharing could not start, when it was asked for.
    sharing_problem: str | None = None


def get_context(conn: HTTPConnection) -> AppContext:
    return cast(AppContext, conn.app.state.context)


Context = Annotated[AppContext, Depends(get_context)]
