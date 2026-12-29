"""The folders the servers are filed in, in the library, and their order.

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


def _read_list(name: str) -> list[str]:
    try:
        data = json.loads((config_dir() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [i for i in data if isinstance(i, str)] if isinstance(data, list) else []


def _write_list(name: str, items: list[str]) -> None:
    text = json.dumps(list(dict.fromkeys(items)), ensure_ascii=False, indent=1)
    write_private(config_dir() / name, text.encode() + b"\n")


def order() -> list[str]:
    """The servers that were moved by hand and those above them, first to last."""
    return _read_list("server-order.json")


def put_in_order(servers: list[str], known: Collection[str]) -> None:
    _check(servers, known)
    _write_list("server-order.json", servers)


def closed() -> list[str]:
    return _read_list("server-closed.json")


def close(nodes: list[str]) -> None:
    """The library names its own rows: what is no longer there does no harm."""
    _write_list("server-closed.json", nodes)


def _check(servers: Collection[str], known: Collection[str]) -> None:
    if unknown := set(servers) - set(known):
        raise ApiException(404, "pve.no_server", f"no server {min(unknown)}")


def file_in(servers: Collection[str], folder: str, known: Collection[str]) -> None:
    """Puts servers in a folder; "" takes them out. Forgets those no longer known."""
    if folder and not is_file_name(folder):
        raise ApiException(422, "library.invalid_name", f"invalid folder name: {folder}")
    _check(servers, known)
    with _lock:
        filed = {k: v for k, v in load().items() if k in known and k not in servers}
        if folder:
            filed.update(dict.fromkeys(servers, folder))
        text = json.dumps(filed, ensure_ascii=False, indent=1)
        write_private(_path(), text.encode() + b"\n")
