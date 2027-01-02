"""Why a VM did not start or a disk was refused, when the message tells it.

The hypervisor has one code for many failures and says the cause in a sentence.
Only sentences seen for real are here; the others are shown as they came.
"""

from __future__ import annotations

import re

from ..errors import BackendError, Conflict, Failed

_CAUSES = [
    (re.compile(pattern), code)
    for pattern, code in (
        (r"No space left on device|Disk quota exceeded", "host.no_space"),
        (r"Cannot allocate memory", "host.no_memory"),
        (r"Read-only file system", "host.read_only"),
        (
            r"(?:[Cc]ould not|[Cc]annot|[Ff]ailed to) (?:open|read|write|access).*"
            r"Input/output error",
            "host.disk_error",
        ),
        (r"Could not open backing file|Cannot access backing file", "vm.parent_missing"),
        (r"Image is corrupt", "vm.disk_damaged"),
        (r"[Uu]nsupported machine type|does not support machine type", "vm.machine_type"),
        (r"guest CPU doesn't match specification", "vm.cpu_missing"),
        (r"Failed to find an available port|Address already in use", "host.port_in_use"),
        (r"VFIO PCI device assignment is not supported", "vm.no_iommu"),
        (r"(?:Cannot access storage file|Could not open) .*No such file", "vm.file_missing"),
        (r"(?:Cannot access storage file|Could not open) .*Permission denied", "vm.file_denied"),
        (r"Is another process using the image", "vm.file_in_use"),
        (r"Image is not in \S+ format", "vm.file_format"),
        (r"vdagent chardev doesn't yet support migration", "vm.copy_paste_unsaved"),
        (r"(?:virgl|rutabaga) is not yet migratable", "vm.no_save_3d"),
        (
            r"cannot migrate a domain with <hostdev|does not support migration through qemu",
            "vm.no_save_device",
        ),
        (r"Unable to find '?efi'? firmware", "vm.no_firmware"),
        (r"tpm-emulator: TPM result for CMD_INIT", "vm.tpm_refused"),
        (r"network '.*' is not active", "net.not_active"),
        (r"Cannot get interface MTU on", "net.no_bridge"),
    )
]


def known_cause(message: str) -> str | None:
    """The code of the cause this message gives, None when it is not a known one."""
    text = " ".join(message.split())
    return next((code for pattern, code in _CAUSES if pattern.search(text)), None)


def failure(message: str) -> BackendError:
    """The error for a failure the hypervisor only describes."""
    cause = known_cause(message)
    return Conflict(cause, message) if cause else Failed("libvirt.error", message)
