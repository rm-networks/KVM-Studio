"""The text of the clipboard of a guest, through its tools.

The console of an ESXi server carries no text the way VNC does: the clipboard
is set and read by a small command, in the session open with the account given.
"""

from __future__ import annotations

import base64
from collections.abc import Sequence

from ..errors import ApiException
from ..services.guest_files import powershell, powershell_text
from .client import EsxiClient
from .guest import ToolsGuest
from .vms import vm_ref

MAX_BYTES = 1024 * 1024
_NO_SESSION, _NO_PROGRAM, _NO_TEXT = 21, 22, 23
_REFUSALS = {
    _NO_SESSION: "guest.no_session",
    _NO_PROGRAM: "guest.no_clipboard",
    _NO_TEXT: "guest.no_text",
}

# The desktop of the account: Wayland first, whose programs also have an X11 display.
_SESSION = f"""
found=
for name in WAYLAND_DISPLAY DISPLAY; do
  for one in /proc/[0-9]*/environ; do
    [ -O "$one" ] && tr '\\0' '\\n' < "$one" 2>/dev/null | grep -q "^$name=." || continue
    found=$one; break 2
  done
done
[ -n "$found" ] || exit {_NO_SESSION}
while IFS= read -r line; do
  case $line in
    WAYLAND_DISPLAY=*|DISPLAY=*|XAUTHORITY=*|XDG_RUNTIME_DIR=*) export "$line";;
  esac
done <<END
$(tr '\\0' '\\n' < "$found")
END
has() {{ command -v "$1" >/dev/null; }}
"""
_SET = f"""{_SESSION}
if [ -n "$WAYLAND_DISPLAY" ] && has wl-copy; then wl-copy --type text/plain < "$1"
elif [ -n "$DISPLAY" ] && has xclip; then xclip -selection clipboard -i "$1"
elif [ -n "$DISPLAY" ] && has xsel; then xsel --clipboard --input < "$1"
else exit {_NO_PROGRAM}; fi
"""
_GET = f"""{_SESSION}
if [ -n "$WAYLAND_DISPLAY" ] && has wl-paste; then set -- wl-paste --no-newline --type text
elif [ -n "$DISPLAY" ] && has xclip; then set -- xclip -selection clipboard -o
elif [ -n "$DISPLAY" ] && has xsel; then set -- xsel --clipboard --output
else exit {_NO_PROGRAM}; fi
said=$(timeout 10 "$@" | head -c {MAX_BYTES} | base64)
[ -n "$said" ] || exit {_NO_TEXT}
printf '%s\\n' "$said"
"""
_WINDOWS = "$ErrorActionPreference = 'Stop'; Add-Type -AssemblyName System.Windows.Forms; "
_WINDOWS_GET = (
    f"{_WINDOWS}$t = [Windows.Forms.Clipboard]::GetText(); if (-not $t) {{ exit {_NO_TEXT} }}; "
    "[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($t))"
)


def _to_desktop(client: EsxiClient, guest: ToolsGuest) -> bool:
    """Whether it is a Windows, whose clipboard belongs to the session on the screen."""
    family = client.get(vm_ref(guest.vm), "guest.guestFamily").get("guest.guestFamily")
    if family is None or family.text != "windowsGuest":
        return False
    # The account first: in the session, a wrong password looks like no session at all.
    guest.exists("C:\\Windows")
    guest.on_desktop = True
    return True


def _run(guest: ToolsGuest, command: Sequence[str]) -> str:
    code, said = guest.run(command)
    if code in _REFUSALS:
        raise ApiException(409, _REFUSALS[code], "")
    if code:
        raise ApiException(409, "guest.agent_refused", f"exit code {code}")
    return said


def put(client: EsxiClient, guest: ToolsGuest, words: str) -> None:
    data = words.encode()
    if len(data) > MAX_BYTES:
        raise ApiException(422, "guest.text_too_long", f"{len(data)} bytes")
    windows = _to_desktop(client, guest)
    # A file and not the command line, which every account of the guest can read.
    with guest.temporary() as path:
        guest.write(path, iter([data]))
        if windows:
            script = (
                f"{_WINDOWS}[Windows.Forms.Clipboard]::SetText("
                f"[IO.File]::ReadAllText({powershell_text(path)}))"
            )
            _run(guest, powershell(script))
        else:
            _run(guest, ["/bin/sh", "-c", _SET, "sh", path])


def get(client: EsxiClient, guest: ToolsGuest) -> str:
    windows = _to_desktop(client, guest)
    said = _run(guest, powershell(_WINDOWS_GET) if windows else ["/bin/sh", "-c", _GET])
    return base64.b64decode(said).decode(errors="replace")
