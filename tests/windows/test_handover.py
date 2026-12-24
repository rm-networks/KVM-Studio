"""The copy between two KVM Studio, with the files, the locks and the qemu-img of Windows."""

import sys

import pytest

from kvmstudio.backend.common import qemu_img
from kvmstudio.backend.windows.programs import find_programs

from ..backend.test_handover import *  # noqa: F403

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="run by tests/backend elsewhere")


@pytest.fixture(autouse=True)
def programs(monkeypatch: pytest.MonkeyPatch) -> None:
    if sys.platform == "win32":
        monkeypatch.setattr(qemu_img, "location", find_programs().qemu_img)
