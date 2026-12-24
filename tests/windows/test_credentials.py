"""Passwords in the Credential Manager of Windows."""

from __future__ import annotations

import os
import sys

import pytest

from kvmstudio.services import keyring

SECRET = "pâsse 'word\" $1"


@pytest.mark.skipif(sys.platform != "win32", reason="the Credential Manager")
def test_the_credential_manager_keeps_it() -> None:
    key = f"test-{os.getpid()}"
    assert keyring.read(key) is None
    keyring.store(key, "Test", SECRET)
    try:
        assert keyring.read(key) == SECRET
    finally:
        keyring.erase(key)
    assert keyring.read(key) is None
