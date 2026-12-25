"""The labs shared by the community: files of the repository of the project.

Read only when the window that lists them is open. The list and the labs come
from one fixed address, over HTTPS, and are checked like any other file.
"""

from __future__ import annotations

import json
import re
import urllib.error
from collections.abc import Callable
from typing import Annotated

from pydantic import BaseModel, StringConstraints, ValidationError

from ..errors import ApiException
from .lab_file import MAX_FILE, LabFile, LabTexts, Line
from .updates import fetch

BASE = "https://raw.githubusercontent.com/rm-networks/KVM-Studio/main/labs"
SHARE = "https://github.com/rm-networks/KVM-Studio/blob/main/labs/README.md"
ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,49}$")


class CatalogueLab(BaseModel):
    id: Annotated[str, StringConstraints(pattern=ID.pattern)]
    title: Line
    summary: Line = ""
    author: Line = ""
    fr: LabTexts | None = None
    vms: int = 0
    memory_mib: int = 0
    disk_gib: int = 0


class Catalogue(BaseModel):
    labs: list[CatalogueLab]


Fetch = Callable[[str, int], bytes]


def _get(name: str, get: Fetch) -> bytes:
    try:
        return get(f"{BASE}/{name}", MAX_FILE)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise ApiException(404, "lab.not_shared", name) from exc
        raise ApiException(502, "lab.library_silent", f"HTTP {exc.code}") from exc
    except (OSError, ValueError) as exc:
        raise ApiException(502, "lab.library_silent", str(exc)) from exc


def catalogue(get: Fetch = fetch) -> Catalogue:
    try:
        return Catalogue.model_validate_json(_get("index.json", get))
    except ValidationError as exc:
        raise ApiException(502, "lab.library_silent", "unreadable list") from exc


def lab(lab_id: str, get: Fetch = fetch) -> LabFile:
    if not ID.match(lab_id):
        raise ApiException(404, "lab.not_shared", lab_id)
    return parse(_get(f"{lab_id}.json", get))


def parse(data: bytes) -> LabFile:
    """A lab from anyone: refused with the place of its first mistake."""
    if len(data) > MAX_FILE:
        raise ApiException(422, "lab.bad_file", "the file is too long")
    try:
        return LabFile.model_validate_json(data)
    except ValidationError as exc:
        first = exc.errors(include_url=False, include_input=False)[0]
        place = ".".join(str(part) for part in first["loc"])
        said = str(first["msg"]).removeprefix("Value error, ")
        raise ApiException(422, "lab.bad_file", f"{place}: {said}" if place else said) from exc


def entry(lab_id: str, found: LabFile) -> CatalogueLab:
    """What the list says of a lab: worked out from the lab itself."""
    texts = found.fr and LabTexts(title=found.fr.title, summary=found.fr.summary)
    return CatalogueLab(
        id=lab_id,
        title=found.title,
        summary=found.summary,
        author=found.author,
        fr=texts,
        vms=len(found.vms),
        memory_mib=sum(vm.memory_mib for vm in found.vms),
        disk_gib=sum(vm.disk_gib for vm in found.vms),
    )


def index(labs: dict[str, LabFile]) -> str:
    """The text of index.json: kept in step by a test."""
    rows = [entry(lab_id, found).model_dump(mode="json") for lab_id, found in sorted(labs.items())]
    return json.dumps({"labs": rows}, indent=2, ensure_ascii=False) + "\n"
