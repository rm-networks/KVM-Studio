"""VM templates: a VM kept as a model, that never starts and is only cloned.

As in Proxmox VE, a template is made from a powered off VM without snapshots,
its disks become read only, and new VMs are full or linked clones of it.
"""

from __future__ import annotations

from ..backend import Backend
from ..context import Context
from ..errors import ApiException

TEMPLATE_KEY = "template"


def is_template(metadata: dict[str, str]) -> bool:
    return metadata.get(TEMPLATE_KEY) == "yes"


def refuse_template(backend: Backend, uuid: str) -> None:
    """For what would write to the disks the clones of a template read."""
    if is_template(backend.vms.record(uuid).metadata):
        raise ApiException(409, "template.read_only", "A template can only be cloned")


def convert(backend: Backend, uuid: str, template: bool) -> None:
    if not template and (clones := backend.vms.linked_clones(uuid)):
        raise ApiException(
            409, "vm.has_linked_clones", "Linked clones depend on it: " + ", ".join(clones)
        )
    backend.vms.set_template(uuid, template)


def not_a_template(ctx: Context, uuid: str) -> None:
    """Route dependency: 409 when the VM of the path is a template."""
    refuse_template(ctx.backend, uuid)
