"""Passwords of servers kept by the system, never in a file of ours.

Linux: the Secret Service of the session (GNOME Keyring, KWallet) through
secret-tool, which reads the password on its standard input. Windows: the
Credential Manager, encrypted for the account.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

from ..errors import ApiException

# The person may have to unlock their keyring first.
_TIMEOUT_S = 90
_TOOL = "secret-tool"
_APP = "kvm-studio"


def _failed(why: object) -> ApiException:
    return ApiException(409, "keyring.failed", str(why))


if sys.platform == "win32":
    from ..winapi import credential_erase, credential_read, credential_write

    def available() -> bool:
        return True

    def store(key: str, _label: str, secret: str) -> None:
        try:
            credential_write(f"{_APP}:{key}", secret.encode())
        except OSError as exc:
            raise _failed(exc) from exc

    def read(key: str) -> str | None:
        try:
            found = credential_read(f"{_APP}:{key}")
        except OSError as exc:
            raise _failed(exc) from exc
        return None if found is None else found.decode()

    def erase(key: str) -> None:
        credential_erase(f"{_APP}:{key}")

else:

    def available() -> bool:
        return bool(shutil.which(_TOOL) and os.environ.get("DBUS_SESSION_BUS_ADDRESS"))

    def _run(verb: str, key: str, *options: str, secret: str | None = None) -> tuple[int, str, str]:
        try:
            done = subprocess.run(  # noqa: S603
                [_TOOL, verb, *options, "application", _APP, "server", key],
                input=secret or "",
                capture_output=True,
                text=True,
                timeout=_TIMEOUT_S,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            # Without the command line: nothing secret is in it, but it tells nothing either.
            raise _failed(type(exc).__name__) from exc
        return done.returncode, done.stdout, done.stderr.strip()

    def store(key: str, label: str, secret: str) -> None:
        code, _out, error = _run("store", key, f"--label={label}", secret=secret)
        if code:
            raise _failed(error or "secret-tool")

    def read(key: str) -> str | None:
        code, out, error = _run("lookup", key)
        if code and error:
            raise _failed(error)
        return out or None

    def erase(key: str) -> None:
        _run("clear", key)
