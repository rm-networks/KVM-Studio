"""Characterization: the domain XML of a new VM, byte for byte.

Every guest profile, and the variants the builder knows (firmware, Secure
Boot, TPM, buses, formats, existing images with their backing chain, several
cards and CD drives, nested virtualization, machine types).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from kvmstudio.backend.linux.xml.domain import DiskSpec, DomainSpec, NicSpec, build_domain
from kvmstudio.backend.profiles import PROFILES, DiskBus, NicModel

from .recorder import compare

UUID = "4f1b2c3d-0000-4000-8000-00000000abcd"
VM = Path("/library/KVM-Studio/VM/Lab/Guest")


def _spec(profile_id: str) -> DomainSpec:
    p = PROFILES[profile_id]
    return DomainSpec(
        name="Guest",
        uuid=UUID,
        profile=p,
        memory_mib=p.memory_mib,
        vcpus=p.vcpus,
        disks=[DiskSpec(VM / "Guest.qcow2", "qcow2", p.disk_bus)],
        iso=Path("/iso/install.iso"),
        nics=[NicSpec("kvmnet8", p.nic_model, f"ks-4f1b2c-{i}") for i in range(p.nics)],
        uefi=p.uefi,
        secure_boot=p.secure_boot,
        tpm=p.tpm,
        nvram=VM / "Guest_VARS.fd" if p.uefi else None,
        folder="Lab",
        machine="pc-q35-10.2",
        library="/library/KVM-Studio/VM",
    )


BUSES: list[DiskBus] = ["virtio", "scsi", "sata", "nvme", "ide"]
CARDS: list[tuple[str, NicModel]] = [
    ("kvmnet8", "virtio"),
    ("LAN-1", "e1000e"),
    ("LAN-2", "rtl8139"),
    ("LAN-3", "vmxnet3"),
]

CASES: dict[str, DomainSpec] = {f"profile-{pid}": _spec(pid) for pid in sorted(PROFILES)}
_linux = _spec("linux")
CASES.update(
    {
        "bios-no-iso": replace(_linux, uefi=False, nvram=None, iso=None),
        "uefi-secure-tpm": replace(_linux, uefi=True, secure_boot=True, tpm=True),
        "raw-sata-two-disks": replace(
            _linux,
            disks=[
                DiskSpec(VM / "Guest.img", "raw", "sata"),
                DiskSpec(VM / "Data.qcow2", "qcow2", "sata"),
            ],
        ),
        "existing-chain": replace(
            _linux,
            disks=[DiskSpec(VM / "Guest.qcow2", "qcow2", "virtio", backing=("/b/base.qcow2",))],
        ),
        "existing-no-chain": replace(
            _linux, disks=[DiskSpec(VM / "Guest.qcow2", "qcow2", "virtio", backing=())]
        ),
        "buses": replace(
            _linux,
            disks=[DiskSpec(VM / f"d-{bus}.qcow2", "qcow2", bus) for bus in BUSES],
        ),
        "four-nics": replace(
            _linux,
            nics=[NicSpec(net, model, f"ks-4f1b2c-{i}") for i, (net, model) in enumerate(CARDS)],
        ),
        "no-nic": replace(_linux, nics=[]),
        "extra-cdroms": replace(_linux, extra_cdroms=[Path("/iso/tools.iso"), Path("/iso/b.iso")]),
        "nested-intel": replace(_spec("nested"), cpu_vendor="intel"),
        "nested-amd": replace(_spec("nested"), cpu_vendor="amd"),
        "machine-plain-q35": replace(_linux, machine="q35"),
        "machine-i440fx": replace(_linux, machine="pc-i440fx-9.0"),
        "qemu-domain": replace(_linux, domain_type="qemu"),
        "folder-root": replace(_linux, folder=""),
        "big": replace(_linux, memory_mib=131072, vcpus=32),
    }
)


@pytest.mark.parametrize("case", sorted(CASES))
def test_domain_xml(case: str) -> None:
    compare(f"domain/{case}.xml", build_domain(CASES[case]))
