"""What the API says about a VM: its state plus its place in the library."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from ..backend import Backend, NotFound
from ..backend.types import DomainState
from ..config import Config
from .library import Drift, Files, placements
from .templates import is_template


@dataclass(frozen=True, slots=True)
class VmEntry:
    uuid: str
    name: str
    state: DomainState
    vcpus: int
    memory_mib: int
    persistent: bool
    folder: str
    managed: bool
    drift: tuple[Drift, ...]
    files: Files
    notes: str = ""
    template: bool = False

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["drift"] = list(self.drift)
        return data


def all_vms(backend: Backend, config: Config) -> list[VmEntry]:
    records = backend.vms.records()
    places = placements(records, config)
    return [
        VmEntry(
            uuid=r.summary.uuid,
            name=r.summary.name,
            state=r.summary.state,
            vcpus=r.summary.vcpus,
            memory_mib=r.summary.memory_mib,
            persistent=r.summary.persistent,
            folder=p.folder,
            managed=p.managed,
            drift=p.drift,
            files=p.files,
            notes=r.notes,
            template=is_template(r.metadata),
        )
        for r, p in zip(records, places, strict=True)
    ]


def one_vm(backend: Backend, config: Config, uuid: str) -> VmEntry | None:
    # The whole list is needed anyway: a VM folder is only "its own" if no
    # other domain uses it.
    return next((e for e in all_vms(backend, config) if e.uuid == uuid), None)


__all__ = ["NotFound", "VmEntry", "all_vms", "one_vm"]
