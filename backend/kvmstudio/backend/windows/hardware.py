"""Memory, processors, network cards and CD drives of a VM.

The definition always changes. When the VM runs, so does QEMU where it can:
a card is plugged, moved to another network or has its cable pulled at once;
the rest waits for the next start.
"""

from __future__ import annotations

import contextlib
import time
from pathlib import Path

from ..common.cpu import check_threads
from ..common.network_rules import check_vlans
from ..errors import BackendError, Conflict, Invalid, NotFound
from ..profiles import NicModel
from ..types import MAX_NICS, Drive, Hardware, Nic
from . import command
from .command import SPARE_PORTS
from .creation import free_target, new_mac
from .networks import Networks
from .runtime import Live, Runtime
from .store import Card, Disk, Machine, Store
from .vms import not_running

UNPLUG_WAIT = 15.0


def drive(disk: Disk) -> Drive:
    return Drive(disk.target, disk.bus, disk.path, disk.device, disk.format)


def _nic(card: Card) -> Nic:
    return Nic(card.mac, card.network, card.model, None, card.connected, tuple(card.vlans))


def _card(machine: Machine, mac: str) -> Card:
    for card in machine.nics:
        if card.mac == mac.lower():
            return card
    raise NotFound("vm.no_nic", f"No network card {mac}")


def _disc(machine: Machine, target: str) -> Disk:
    for disk in machine.drives("cdrom"):
        if disk.target == target:
            return disk
    raise NotFound("vm.no_cdrom", f"No CD/DVD drive {target}")


def free_port(runtime: Runtime, uuid: str) -> str:
    """A PCI Express slot of the running VM with nothing in it."""
    taken = {
        bus["qdev_id"]
        for root in runtime.execute(uuid, "query-pci")
        for bus in root["devices"]
        if bus.get("pci_bridge", {}).get("devices")
    }
    for index in range(SPARE_PORTS):
        if command.spare_port(index) not in taken:
            return command.spare_port(index)
    raise Conflict("disk.hotplug_refused", "No free slot: power the virtual machine off first")


def unplug_device(runtime: Runtime, uuid: str, device: str) -> bool:
    """Ask the guest to let a device go; False when it does not."""

    def present() -> bool:
        found = runtime.execute(uuid, "qom-list", path="/machine/peripheral")
        return any(item["name"] == device for item in found)

    if not present():
        return True
    runtime.execute(uuid, "device_del", id=device)
    deadline = time.monotonic() + UNPLUG_WAIT
    while time.monotonic() < deadline:
        if not present():
            return True
        time.sleep(0.2)
    return False


class HardwareOf:
    def __init__(self, store: Store, runtime: Runtime, networks: Networks) -> None:
        self._store = store
        self._runtime = runtime
        self._networks = networks

    def get(self, uuid: str) -> Hardware:
        machine = self._store.get(uuid)
        live = self._runtime.live(uuid)
        shown = live.machine if live is not None else machine
        return Hardware(
            memory_mib=shown.memory_mib,
            vcpus=shown.vcpus,
            active=live is not None,
            threads=shown.threads,
            disks=[drive(d) for d in shown.drives("disk")],
            cdroms=[drive(d) for d in shown.drives("cdrom")],
            nics=[_nic(c) for c in shown.nics],
        )

    def set_cpu_memory(
        self, uuid: str, memory_mib: int, vcpus: int, threads: int | None = None
    ) -> bool:
        with self._store.edit(uuid) as machine:
            threads = threads or (machine.threads if vcpus % machine.threads == 0 else 1)
            check_threads(vcpus, threads)
            machine.memory_mib, machine.vcpus, machine.threads = memory_mib, vcpus, threads
        return self._runtime.active(uuid)

    def set_notes(self, uuid: str, notes: str) -> None:
        with self._store.edit(uuid) as machine:
            machine.notes = notes

    # Network cards

    def add_nic(self, uuid: str, network: str, model: NicModel) -> Nic:
        self._networks.check_known(network)
        with self._store.edit(uuid) as machine:
            if len(machine.nics) >= MAX_NICS:
                raise Invalid("vm.too_many_nics", f"at most {MAX_NICS} network cards")
            card = Card(new_mac(self._store), network, model)
            live = self._runtime.live(uuid)
            if live is not None:
                self._plug(live, card)
            machine.nics.append(card)
        return _nic(card)

    def _plug(self, live: Live, card: Card) -> None:
        uuid = live.machine.uuid
        if card.model == "rtl8139":
            raise Conflict("disk.hotplug_refused", "This card model is only added powered off")
        port = free_port(self._runtime, uuid)
        live.machine.moved()
        self._networks.plug(card)
        end = command.netdev(card, self._runtime.sockets(uuid))
        try:
            self._runtime.execute(uuid, "netdev_add", **end)
            try:
                self._runtime.execute(uuid, "device_add", **command.nic_device(card, port))
            except BackendError:
                self._runtime.execute(uuid, "netdev_del", id=end["id"])
                raise
        except BackendError:
            self._networks.unplug(card)
            raise
        live.machine.slots[f"{end['id']}-dev"] = port
        live.machine.nics.append(card)
        self._runtime.save_live(live)

    def update_nic(
        self,
        uuid: str,
        mac: str,
        *,
        network: str | None = None,
        model: NicModel | None = None,
        connected: bool | None = None,
        vlans: tuple[int, ...] | None = None,
    ) -> bool:
        if network is not None:
            self._networks.check_known(network)
        restart = False
        with self._store.edit(uuid) as machine:
            card = _card(machine, mac)
            if vlans is not None:
                vlans = check_vlans(vlans)
            tags = tuple(card.vlans) if vlans is None else vlans
            if tags and not self._networks.has_vlans(network or card.network):
                if vlans:
                    raise Conflict("net.no_vlans", f"VLANs are off on {network or card.network}")
                vlans = ()  # those of the former network mean nothing on this one
            live = self._runtime.live(uuid)
            if live is not None:
                with contextlib.suppress(NotFound):
                    running = _card(live.machine, mac)
                    restart = model is not None and model != running.model
                    self._change_live(live, running, network, connected, vlans)
            if network is not None:
                card.network = network
            if model is not None:
                card.model = model
            if connected is not None:
                card.connected = connected
            if vlans is not None:
                card.vlans = list(vlans)
        return restart

    def _change_live(
        self,
        live: Live,
        card: Card,
        network: str | None,
        connected: bool | None,
        vlans: tuple[int, ...] | None,
    ) -> None:
        tags = card.vlans
        if vlans is not None:
            card.vlans = list(vlans)
        if network is not None and network != card.network:
            former = card.network
            self._networks.unplug(card)
            card.network = network
            try:
                self._networks.plug(card)
            except BackendError:
                card.network, card.vlans = former, tags
                self._networks.plug(card)
                raise
        elif card.vlans != tags:
            self._networks.change_vlans(card)
        if connected is not None and connected != card.connected:
            self._runtime.execute(
                live.machine.uuid, "set_link", name=command.card_id(card.mac), up=connected
            )
            card.connected = connected
        self._runtime.save_live(live)

    def new_mac(self, uuid: str, mac: str) -> str:
        not_running(self._runtime, uuid)
        with self._store.edit(uuid) as machine:
            card = _card(machine, mac)
            old, card.mac = card.mac, new_mac(self._store)
            machine.boot = [(k, card.mac if i == old else i) for k, i in machine.boot]
        return card.mac

    def remove_nic(self, uuid: str, mac: str) -> None:
        with self._store.edit(uuid) as machine:
            card = _card(machine, mac)
            live = self._runtime.live(uuid)
            if live is not None:
                self._unplug(live, mac)
            machine.nics.remove(card)
            machine.boot = [(k, i) for k, i in machine.boot if i != card.mac]

    def _unplug(self, live: Live, mac: str) -> None:
        running = next((c for c in live.machine.nics if c.mac == mac.lower()), None)
        if running is None:
            return
        uuid, end = live.machine.uuid, command.card_id(running.mac)
        if not unplug_device(self._runtime, uuid, f"{end}-dev"):
            raise Conflict("disk.unplug_refused", "the guest did not release the card")
        self._runtime.execute(uuid, "netdev_del", id=end)
        self._networks.unplug(running)
        live.machine.moved()
        live.machine.slots.pop(f"{end}-dev", None)
        live.machine.nics.remove(running)
        self._runtime.save_live(live)

    # CD drives

    def add_cdrom(self, uuid: str, path: str | None) -> tuple[str, bool]:
        with self._store.edit(uuid) as machine:
            target = free_target("sata", machine)
            machine.disks.append(Disk(target, "sata", path, "raw", "cdrom"))
        # SATA drives cannot be added to a running machine.
        return target, self._runtime.active(uuid)

    def remove_cdrom(self, uuid: str, target: str) -> bool:
        with self._store.edit(uuid) as machine:
            machine.disks.remove(_disc(machine, target))
            machine.boot = [(k, i) for k, i in machine.boot if (k, i) != ("cdrom", target)]
        return self._runtime.active(uuid)

    def set_media(self, uuid: str, target: str, path: str | None) -> None:
        live = self._runtime.live(uuid)
        running = (
            next((d for d in live.machine.drives("cdrom") if d.target == target), None)
            if live is not None
            else None
        )
        if live is not None and running is not None:
            self._change_disc(uuid, running, path)
            running.path = path
            self._runtime.save_live(live)
        with self._store.edit(uuid) as machine:
            if running is None or any(d.target == target for d in machine.drives("cdrom")):
                _disc(machine, target).path = path

    def _change_disc(self, uuid: str, running: Disk, path: str | None) -> None:
        if path is not None and not Path(path).is_file():
            raise NotFound("vm.no_disk", f"{path} is not a file")
        device = command.device_id(running.target)
        # A guest that locked the tray (a mounted CD) does not keep it.
        self._runtime.execute(uuid, "blockdev-open-tray", id=device, force=True)
        self._runtime.execute(uuid, "blockdev-remove-medium", id=device)
        if running.path is not None:
            self._runtime.execute(uuid, "blockdev-del", **{"node-name": _node(running)})
        if path is not None:
            disc = Disk(running.target, "sata", path, "raw", "cdrom")
            self._runtime.execute(uuid, "blockdev-add", **command.blockdev(disc))
            self._runtime.execute(
                uuid, "blockdev-insert-medium", **{"id": device, "node-name": _node(running)}
            )
        self._runtime.execute(uuid, "blockdev-close-tray", id=device)


def _node(disk: Disk) -> str:
    return command.node_name(disk.target)
