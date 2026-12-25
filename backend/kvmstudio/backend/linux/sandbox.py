"""What changes when KVM Studio is the Flatpak: the computer is seen from a sandbox.

Its other accounts do not exist there: a file of root or of QEMU belongs to
NOBODY, and the entry of an ACL for them names NO_ID.
"""

from __future__ import annotations

from pathlib import Path

# The /etc of the computer, which the manifest asks for.
HOST_ETC = Path("/run/host/etc")
NOBODY = 65534
NO_ID = 0xFFFFFFFF


def in_flatpak() -> bool:
    return Path("/.flatpak-info").is_file()


def host_group(name: str, etc: Path = HOST_ETC) -> list[str] | None:
    """The accounts of a group of the computer; None when it has no such group."""
    try:
        lines = (etc / "group").read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in lines:
        fields = line.split(":")
        if len(fields) == 4 and fields[0] == name:
            return [member for member in fields[3].split(",") if member]
    return None
