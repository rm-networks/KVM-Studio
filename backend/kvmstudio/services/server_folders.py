"""The folders the servers are filed in, in the library.

Only a way to show them: nothing on the servers, and no folder on the disk. A
folder is there as long as a server is in it.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Collection
from pathlib import Path

from ..config import config_dir
from ..errors import ApiException
from ..names import is_file_name
from ..private_files import write_private

_lock = threading.Lock()


def _path() -> Path:
    return config_dir() / "server-folders.json"


def load() -> dict[str, str]:
    """The folder of each server that has one, by the id of the server."""
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, str) and is_file_name(v)}


def file_in(servers: Collection[str], folder: str, known: Collection[str]) -> None:
    """Puts servers in a folder; "" takes them out. Forgets those no longer known."""
    if folder and not is_file_name(folder):
        raise ApiException(422, "library.invalid_name", f"invalid folder name: {folder}")
    if unknown := set(servers) - set(known):
        raise ApiException(404, "pve.no_server", f"no server {min(unknown)}")
    with _lock:
        filed = {k: v for k, v in load().items() if k in known and k not in servers}
        if folder:
            filed.update(dict.fromkeys(servers, folder))
        text = json.dumps(filed, ensure_ascii=False, indent=1)
        write_private(_path(), text.encode() + b"\n")
