"""Passwords of servers kept in the keyring of the system, when the person asks for it."""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Callable
from typing import Any, Protocol, TypeVar, cast

from fastapi import APIRouter
from pydantic import BaseModel

from .. import APP_NAME
from ..errors import ApiException
from ..services import keyring

router = APIRouter(prefix="/keyring")
log = logging.getLogger(__name__)


class KeyringState(BaseModel):
    available: bool


@router.get("")
def state() -> KeyringState:
    return KeyringState(available=keyring.available())


class Known(Protocol):
    @property
    def id(self) -> str: ...
    @property
    def host(self) -> str: ...
    @property
    def saved(self) -> bool: ...
    def model_copy(self, *, update: Any) -> Any: ...


K = TypeVar("K", bound=Known)


def sign_in(
    known: K | None,
    password: str,
    remember: bool | None,
    connect: Callable[[str], K],
    mark: Callable[[str, bool], None],
) -> K:
    """Connect with the password given, or the one kept for this very server.

    remember: keep it, forget the one kept, or None to leave things as they are.
    """
    if not password:
        if known is None or not known.saved:
            raise ApiException(409, "keyring.nothing", "no password")
        password = keyring.read(known.id) or ""
        if not password:  # removed from the keyring by the person
            mark(known.id, False)
            raise ApiException(409, "keyring.nothing", "no password")
    server = connect(password)
    if remember is None:
        return server
    try:
        if remember:
            keyring.store(server.id, f"{APP_NAME}: {server.host}", password)
        elif server.saved:
            keyring.erase(server.id)
        kept = remember
    except ApiException as exc:  # connected all the same: the answer says it is not kept
        log.warning("password of %s not kept: %s", server.host, exc.detail)
        kept = False
    mark(server.id, kept)
    return cast(K, server.model_copy(update={"saved": kept}))


def forget(server: Known) -> None:
    if server.saved:
        with contextlib.suppress(ApiException):
            keyring.erase(server.id)
