"""The blue screens a Windows guest had, read in its own event log (F-131).

Windows writes one at the start that follows, with its stop code and where the
memory dump is. The guest agent reads it: nothing is watched meanwhile, and no
device is added to the virtual machine.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..errors import ApiException
from .guest_files import GuestFiles, powershell

MOST = 10
# Event 1001 has the code and the dump. Without a dump there is only event 41,
# whose first value is the code, 0 for a power cut.
_SCRIPT = f"""
$ErrorActionPreference = 'SilentlyContinue'
$at = {{ param($e) $e.TimeCreated.ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ') }}
Get-WinEvent -MaxEvents {MOST} -FilterHashtable @{{LogName='System'; Id=1001;
  ProviderName='Microsoft-Windows-WER-SystemErrorReporting'}} | ForEach-Object {{
  'dump|' + (& $at $_) + '|' + $_.Properties[0].Value + '|' + $_.Properties[1].Value }}
Get-WinEvent -MaxEvents {MOST} -FilterHashtable @{{LogName='System'; Id=41;
  ProviderName='Microsoft-Windows-Kernel-Power'}} | ForEach-Object {{
  'stop|' + (& $at $_) + '|' + ('0x{{0:x8}}' -f [int64]$_.Properties[0].Value) + '|' }}
exit 0
"""
_LINE = re.compile(
    r"(dump|stop)\|(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)\|(0x[0-9a-fA-F]{8,16})([^|]*)\|(.*)"
)


@dataclass(frozen=True, slots=True)
class BlueScreen:
    # In UTC, as 2026-01-31T12:00:00Z.
    time: str
    # Eight hexadecimal digits, as Microsoft lists them: 0x0000007e.
    code: str
    # The four values that go with it, for who looks further.
    parameters: str
    # The file it left in the guest, "" without one.
    dump: str


def read(text: str) -> list[BlueScreen]:
    """The most recent first, each one once."""
    dumps: list[BlueScreen] = []
    stops: list[BlueScreen] = []
    for line in text.splitlines():
        found = _LINE.fullmatch(line.strip())
        if found is None:
            continue
        kind, time, code, rest, dump = found.groups()
        code = f"0x{int(code, 16) & 0xFFFFFFFF:08x}"
        if int(code, 16) == 0:
            continue
        screen = BlueScreen(time, code, rest.strip(" ()"), dump.strip())
        (dumps if kind == "dump" else stops).append(screen)
    # The two events of a same start are written within the same minutes.
    told = {(s.code, s.time[:15]) for s in dumps}
    found_all = dumps + [s for s in stops if (s.code, s.time[:15]) not in told]
    return sorted(found_all, key=lambda s: s.time, reverse=True)[:MOST]


def blue_screens(guest: GuestFiles) -> list[BlueScreen]:
    code, said = guest.run(powershell(_SCRIPT))
    if code != 0:
        raise ApiException(409, "guest.agent_refused", f"powershell: exit code {code}")
    return read(said)
