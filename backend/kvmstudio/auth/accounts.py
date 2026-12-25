"""The accounts of LAN sharing (F-105): a name, a password and what it may do.

A "guest" manages the VMs, a "viewer" only looks at them; neither touches the
host (roles.py). Either may be kept to some of the VMs. The accounts are kept in
accounts.json of the settings folder, readable by the user alone, with an argon2 hash
in place of each password.

Before 1.2.2 there was one account without a name, whose hash was in guest.hash:
it is read as the account "guest", which is also who signs in without a name.
"""

from __future__ import annotations

import contextlib
import re
import threading
from pathlib import Path
from typing import Literal

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error
from pydantic import BaseModel, TypeAdapter, ValidationError

from ..config import config_dir
from ..private_files import write_private

DEFAULT = "guest"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,31}$")
MAX_ACCOUNTS = 50
MIN_PASSWORD = 8
MAX_PASSWORD = 256

AccountRole = Literal["guest", "viewer"]

_hasher = PasswordHasher()
_lock = threading.Lock()


class Account(BaseModel):
    name: str
    role: AccountRole
    hash: str
    # The UUIDs of the only VMs it reaches; None for all, those to come included.
    vms: list[str] | None = None


_LIST = TypeAdapter(list[Account])


def accounts_path() -> Path:
    return config_dir() / "accounts.json"


def former_path() -> Path:
    return config_dir() / "guest.hash"


def fold(name: str) -> str:
    """Names are the same whatever their case; none is the guest."""
    return name.strip().lower() or DEFAULT


def all_accounts() -> list[Account]:
    try:
        return _LIST.validate_json(accounts_path().read_bytes())
    except FileNotFoundError:
        pass
    except (OSError, ValidationError):
        return []  # nobody comes in with a file that cannot be read
    try:
        hash_ = former_path().read_text(encoding="ascii").strip()
    except (OSError, ValueError):
        return []
    return [Account(name=DEFAULT, role="guest", hash=hash_)] if hash_ else []


def find(name: str) -> Account | None:
    return next((a for a in all_accounts() if a.name == name), None)


def _save(accounts: list[Account]) -> None:
    write_private(accounts_path(), _LIST.dump_json(accounts, indent=2) + b"\n")
    with contextlib.suppress(FileNotFoundError):
        former_path().unlink()


def put(name: str, role: AccountRole, password: str | None, vms: list[str] | None = None) -> None:
    """Make an account, or change it; without a password it keeps the one it has.

    KeyError when a new account comes without one.
    """
    with _lock:
        accounts = all_accounts()
        known = next((a for a in accounts if a.name == name), None)
        if password is None and known is None:
            raise KeyError(name)
        hash_ = _hasher.hash(password) if password is not None else known.hash  # type: ignore[union-attr]
        kept = [a for a in accounts if a.name != name]
        new = Account(name=name, role=role, hash=hash_, vms=vms)
        _save(sorted([*kept, new], key=lambda a: a.name))


def remove(name: str) -> bool:
    with _lock:
        accounts = all_accounts()
        kept = [a for a in accounts if a.name != name]
        if len(kept) == len(accounts):
            return False
        _save(kept)
        return True


# What an unknown name is checked against: it takes as long as a known one.
_NOBODY = _hasher.hash("nobody has this password")


def check(name: str, password: str) -> Account | None:
    """The account, when this is its password."""
    account = find(fold(name))
    try:
        _hasher.verify(account.hash if account else _NOBODY, password)
    # A malformed hash raises InvalidHash in argon2-cffi 21 (Debian 13) and
    # InvalidHashError later, both ValueError: only Argon2Error exists everywhere.
    except (ValueError, Argon2Error):
        return None
    return account
