"""CD images without the xorriso program, which Windows does not have."""

from __future__ import annotations

from pathlib import Path

import pycdlib
from pycdlib.pycdlibexception import PyCdlibException

from ..errors import Failed


def extract(iso: Path, name: str, dest: Path) -> None:
    """Copy a file of the top folder of an ISO image, which is only read."""
    image = pycdlib.PyCdlib()
    try:
        image.open(str(iso))
        try:
            kind = "joliet_path" if image.has_joliet() else "rr_path"
            image.get_file_from_iso(str(dest), **{kind: f"/{name}"})
        finally:
            image.close()
    except (PyCdlibException, OSError) as exc:
        dest.unlink(missing_ok=True)
        raise Failed("guest.iso_failed", str(exc)) from exc


def write_cd(content: Path, label: str, dest: Path) -> None:
    """A CD with the files of a folder: long names for Windows (Joliet) and for
    Linux (Rock Ridge, scripts executable)."""
    image = pycdlib.PyCdlib()
    try:
        image.new(interchange_level=3, joliet=3, rock_ridge="1.09", vol_ident=label)
        for number, path in enumerate(sorted(content.iterdir())):
            image.add_file(
                str(path),
                # Nobody reads this name: only systems of the eighties lack the two others.
                iso_path=f"/FILE{number}.;1",
                rr_name=path.name,
                joliet_path=f"/{path.name}",
                file_mode=0o100555 if path.suffix == ".sh" else 0o100444,
            )
        image.write(str(dest))
        image.close()
    except (PyCdlibException, OSError) as exc:
        dest.unlink(missing_ok=True)
        raise Failed("guest.iso_failed", str(exc)) from exc
