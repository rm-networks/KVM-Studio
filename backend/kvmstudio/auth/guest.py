"""Sessions of LAN sharing (F-100, F-105), and the lockout of failed logins.

A login opens a session (cookie, HttpOnly, Secure, SameSite=Strict) that expires
after inactivity. Too many failures from one address lock it out for a while.
The accounts themselves are in accounts.py.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from .accounts import DEFAULT, AccountRole

COOKIE = "kvmstudio_session"
SESSION_IDLE_S = 30 * 60
# Even in use, a session ends: the password is asked again the next day.
SESSION_MAX_S = 24 * 60 * 60
LOCKOUT_S = 5 * 60
MAX_ADDRESSES = 4096
# argon2id takes 64 MiB per check: a few at a time, whatever comes in.
MAX_CHECKS = 3


@dataclass(slots=True)
class Session:
    address: str
    created: float
    seen: float
    # Names it to the owner: the id itself would open the session.
    ref: str
    account: str = DEFAULT
    role: AccountRole = "guest"
    # The only VMs it reaches; None for all.
    vms: frozenset[str] | None = None


@dataclass(frozen=True, slots=True)
class OpenSession:
    """A session as the owner sees it; the times are ages in seconds."""

    ref: str
    address: str
    age: float
    idle: float
    account: str


class GuestSessions:
    """Open guest sessions, by random id.

    One is forgotten after SESSION_IDLE_S without a request, or SESSION_MAX_S
    after the login.
    """

    def __init__(self, idle: float = SESSION_IDLE_S, longest: float = SESSION_MAX_S) -> None:
        self._idle = idle
        self._longest = longest
        self._sessions: dict[str, Session] = {}
        self._lock = threading.Lock()

    def open(
        self,
        address: str,
        account: str = DEFAULT,
        role: AccountRole = "guest",
        vms: frozenset[str] | None = None,
    ) -> str:
        sid = secrets.token_urlsafe(32)
        now = time.monotonic()
        with self._lock:
            ref = secrets.token_hex(8)
            self._sessions[sid] = Session(address, now, now, ref, account, role, vms)
        return sid

    def touch(self, sid: str | None) -> Session | None:
        """The session when it is open; it then lasts SESSION_IDLE_S longer."""
        if not sid:
            return None
        now = time.monotonic()
        with self._lock:
            self._expire(now)
            session = self._sessions.get(sid)
            if session is not None:
                session.seen = now
            return session

    def alive(self, sid: str) -> bool:
        """Whether it is open, without making it last."""
        with self._lock:
            self._expire(time.monotonic())
            return sid in self._sessions

    def all(self) -> list[OpenSession]:
        now = time.monotonic()
        with self._lock:
            self._expire(now)
            return [
                OpenSession(s.ref, s.address, now - s.created, now - s.seen, s.account)
                for s in self._sessions.values()
            ]

    def close_ref(self, ref: str) -> str | None:
        """The address of the session it closed."""
        with self._lock:
            for sid, session in self._sessions.items():
                if session.ref == ref:
                    del self._sessions[sid]
                    return session.address
        return None

    def close(self, sid: str | None) -> bool:
        """False when there was no such session."""
        with self._lock:
            return self._sessions.pop(sid or "", None) is not None

    def close_account(self, account: str) -> None:
        with self._lock:
            for sid in [s for s, v in self._sessions.items() if v.account == account]:
                del self._sessions[sid]

    def count(self) -> int:
        with self._lock:
            self._expire(time.monotonic())
            return len(self._sessions)

    def _expire(self, now: float) -> None:
        for sid in [
            s
            for s, v in self._sessions.items()
            if now - v.seen > self._idle or now - v.created > self._longest
        ]:
            del self._sessions[sid]


class LoginLimiter:
    """Temporary lockout of an address after max_attempts logins without success.

    An attempt is counted before its password is checked, under the lock, so
    requests sent together cannot all pass before the first failure is noted.
    Addresses not seen for a lockout period are forgotten, and at most
    max_addresses are remembered.
    """

    def __init__(
        self,
        max_attempts: int,
        lockout: float = LOCKOUT_S,
        max_addresses: int = MAX_ADDRESSES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max = max_attempts
        self._lockout = lockout
        self._max_addresses = max_addresses
        self._clock = clock
        self._attempts: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def reserve(self, address: str) -> int:
        """Counts an attempt: 0 if it may go on, else the seconds left to wait."""
        now = self._clock()
        with self._lock:
            self._purge(now)
            recent = self._attempts.get(address, [])
            if len(recent) >= self._max:
                return max(1, int(self._lockout - (now - recent[-self._max])))
            self._attempts.pop(address, None)  # most recent last, for the purge
            self._attempts[address] = [*recent, now]
            return 0

    def succeeded(self, address: str) -> None:
        with self._lock:
            self._attempts.pop(address, None)

    def tracked(self) -> int:
        with self._lock:
            return len(self._attempts)

    def _purge(self, now: float) -> None:
        for address in list(self._attempts):
            recent = [t for t in self._attempts[address] if now - t < self._lockout]
            if recent:
                self._attempts[address] = recent
            else:
                del self._attempts[address]
        while len(self._attempts) >= self._max_addresses:
            self._attempts.pop(next(iter(self._attempts)))
