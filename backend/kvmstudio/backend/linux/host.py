"""The host as libvirt and the kernel describe it."""

from __future__ import annotations

from dataclasses import replace

import libvirt
from lxml import etree

from ..profiles import DiskBus, NicModel
from ..types import HostHardware, HostInfo, KvmState
from . import host_kvm
from .connection import LibvirtConnection
from .errors import facet

ALL_BUSES: list[DiskBus] = ["virtio", "scsi", "sata", "nvme", "ide"]
NIC_MODELS: list[NicModel] = ["virtio", "e1000e", "rtl8139", "vmxnet3"]


def _domain_caps(c: libvirt.virConnect) -> tuple[list[DiskBus], bool, bool, bool]:
    """Disk buses, UEFI, Secure Boot and TPM support; generous defaults if unknown."""
    try:
        xml = c.getDomainCapabilities(None, "x86_64", "q35", "kvm", 0)
    except libvirt.libvirtError:
        return ALL_BUSES, True, True, True
    root = etree.fromstring(xml.encode(), parser=etree.XMLParser(resolve_entities=False))
    buses = {v.text for v in root.iterfind("devices/disk/enum[@name='bus']/value")}
    firmware = {v.text for v in root.iterfind("os/enum[@name='firmware']/value")}
    secure = {v.text for v in root.iterfind("os/loader/enum[@name='secure']/value")}
    tpm = root.find("devices/tpm[@supported='yes']") is not None
    return (
        [b for b in ALL_BUSES if b in buses] or ALL_BUSES,
        "efi" in firmware,
        "yes" in secure,
        tpm,
    )


@facet
class Host:
    def __init__(self, conn: LibvirtConnection) -> None:
        self._conn = conn

    def info(self) -> HostInfo:
        return self._conn.host_info()

    def hardware(self) -> HostHardware:
        def op(c: libvirt.virConnect) -> HostHardware:
            info = c.getInfo()
            buses, uefi, secure, tpm = _domain_caps(c)
            return HostHardware(
                cpus=info[2],
                cores=info[4] * info[5] * info[6] or None,
                memory_mib=info[1],
                disk_buses=buses,
                nic_models=NIC_MODELS,
                uefi=uefi,
                secure_boot=secure,
                tpm=tpm,
            )

        return self._conn.run(op)

    def memory_used_by_vms(self) -> int:
        """Bytes of host memory the running VMs hold."""
        from .host_memory import used_by_vms

        return self._conn.run(used_by_vms)

    def kvm(self) -> KvmState | None:
        """KVM on this host; None for a connection that does not use it (test driver)."""
        if not self._conn.uri.startswith("qemu"):
            return None
        state = host_kvm.kvm_state()
        if state.problem == "dev_kvm_denied" and self._conn.uri.startswith("qemu:///system"):
            # QEMU runs under an account of its own there: ours needs no access.
            return replace(state, problem=None)
        return state
