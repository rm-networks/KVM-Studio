"""Names people give to VMs and folders, which become names of files."""

from __future__ import annotations

import re
import sys

_POSIX = re.compile(r"^(?![.\s])[^/\\\x00-\x1f\x7f]{1,64}(?<!\s)$")
# Windows also refuses these characters and a final dot, and gives a few
# names to devices whatever their extension: "aux.txt" is not a file.
_WINDOWS = re.compile(
    r"^(?![.\s])"
    r"(?!(?i:con|prn|aux|nul|conin\$|conout\$|com[0-9¹²³]|lpt[0-9¹²³])\s*(?:\.|$))"
    r"[^/\\\x00-\x1f\x7f<>:\"|?*]{1,64}(?<![\s.])$"
)


def is_file_name(name: str, *, windows: bool = sys.platform == "win32") -> bool:
    return (_WINDOWS if windows else _POSIX).fullmatch(name) is not None
