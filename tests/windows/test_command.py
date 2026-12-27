"""The command line of a VM, and the files that describe VMs."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest

from kvmstudio.backend import Conflict, NotFound
from kvmstudio.backend.windows import command
from kvmstudio.backend.windows.command import Engine, Sockets
from kvmstudio.backend.windows.qmp import Qmp, QmpClosed
from kvmstudio.backend.windows.store import Card, Disk, Machine, Store

QEMU = shutil.which("qemu-system-x86_64")
needs_qemu = pytest.mark.skipif(QEMU is None, reason="QEMU is not installed")
ENGINE = Engine("tcg", "max", Path("/firmware.fd"), Path("/secure.fd"), Path("/secure.json"))


def machine(**values: object) -> Machine:
    given = {"uuid": str(uuid4()), "name": "web", "memory_mib": 128, "vcpus": 1, "machine": "q35"}
    return Machine(**{**given, **values})  # type: ignore[arg-type]


def blockdevs(args: list[str]) -> dict[str, dict[str, object]]:
    nodes = [json.loads(args[i + 1]) for i, a in enumerate(args) if a == "-blockdev"]
    return {n["node-name"]: n for n in nodes}


def test_a_name_cannot_add_an_option(tmp_path: Path) -> None:
    path = "/vm/a,format=raw,file=/etc/shadow.qcow2"
    vm = machine(name="web,debug-threads=on", disks=[Disk("vda", "virtio", path, "qcow2")])
    args = command.build(vm, ENGINE, Sockets(tmp_path, vm.uuid))
    assert args[args.index("-name") + 1] == "web,,debug-threads=on"
    assert blockdevs(args)["disk-vda"]["file"]["filename"] == path  # type: ignore[index]


def test_the_header_of_an_image_never_chooses_its_base(tmp_path: Path) -> None:
    alone = Disk("vda", "virtio", "/vm/a.qcow2", "qcow2")
    linked = Disk("vdb", "virtio", "/vm/b.qcow2", "qcow2", backing=[("/vm/base.img", "raw")])
    vm = machine(disks=[alone, linked])
    nodes = blockdevs(command.build(vm, ENGINE, Sockets(tmp_path, vm.uuid)))
    assert nodes["disk-vda"]["backing"] is None
    base = nodes["disk-vdb"]["backing"]
    assert base == {
        "driver": "raw",
        "read-only": True,
        "file": {"driver": "file", "filename": "/vm/base.img"},
    }


@pytest.mark.parametrize(("amd", "cpu"), [(False, "host"), (True, "host,topoext=on")])
def test_cores_and_threads(tmp_path: Path, amd: bool, cpu: str) -> None:
    engine = replace(ENGINE, accelerator="whpx", cpu="host", amd=amd)
    vm = machine(vcpus=8, threads=2)
    args = command.build(vm, engine, Sockets(tmp_path, vm.uuid))
    assert args[args.index("-smp") + 1] == "8,sockets=1,cores=4,threads=2"
    assert args[args.index("-cpu") + 1] == cpu


def test_virtualization_hidden_from_the_guest(tmp_path: Path) -> None:
    vm = machine(nested=False)
    args = command.build(vm, replace(ENGINE, cpu="host"), Sockets(tmp_path, vm.uuid))
    assert args[args.index("-cpu") + 1] == "host,-vmx,-svm"


def test_a_disc_is_read_only(tmp_path: Path) -> None:
    vm = machine(disks=[Disk("sda", "sata", "/iso/a.iso", "raw", "cdrom")])
    assert blockdevs(command.build(vm, ENGINE, Sockets(tmp_path, vm.uuid)))["disk-sda"]["read-only"]


@needs_qemu
def test_qemu_accepts_every_device(tmp_path: Path) -> None:
    """One VM with every kind of disk and card, started for real."""
    disks = []
    for index, bus in enumerate(["virtio", "scsi", "sata", "nvme", *["sata"] * 6]):
        path = tmp_path / f"disk, {index}.qcow2"
        subprocess.run(  # noqa: S603
            ["qemu-img", "create", "-q", "-f", "qcow2", str(path), "8M"],  # noqa: S607
            check=True,
        )
        disks.append(Disk(f"d{index}", bus, str(path), "qcow2"))
    disks.append(Disk("cd", "sata", None, "raw", "cdrom"))
    nics = [
        Card(f"52:54:00:00:00:0{i}", "kvmnet8", model)
        for i, model in enumerate(command.NIC_DEVICES)
    ]
    vm = machine(
        disks=disks, nics=nics, serial=True, video="virtio",
        boot=[("cdrom", "cd"), ("disk", "d0"), ("nic", nics[0].mac)],
    )  # fmt: skip
    sockets = Sockets(tmp_path, vm.uuid)
    args = [str(QEMU), *command.build(vm, ENGINE, sockets), "-S"]
    with (tmp_path / "log").open("wb") as log:
        proc = subprocess.Popen(args, stderr=log)  # noqa: S603
    try:
        qmp = None
        deadline = time.monotonic() + 30
        while qmp is None and proc.poll() is None and time.monotonic() < deadline:
            try:
                qmp = Qmp(sockets.control)
            except QmpClosed:
                time.sleep(0.05)
        assert qmp is not None, (tmp_path / "log").read_text()
        assert qmp.execute("query-status")["status"] == "prelaunch"
        drives = {b["qdev"].split("/")[-1] for b in qmp.execute("query-block") if b.get("qdev")}
        assert len(drives) == len(disks)
        for path in (sockets.display, sockets.serial, sockets.agent):
            assert path.exists()
        qmp.execute("quit")
        assert proc.wait(10) == 0
    finally:
        proc.kill()
        proc.wait()


def test_a_vm_comes_back_from_its_file_as_it_was(tmp_path: Path) -> None:
    store = Store(tmp_path)
    vm = machine(
        name="été",
        disks=[Disk("vda", "virtio", "/vm/a.qcow2", "qcow2", backing=[("/b.qcow2", "qcow2")])],
        nics=[Card("52:54:00:00:00:01", "kvmnet8", "virtio", connected=False)],
        boot=[("disk", "vda")],
        metadata={"folder": "lab"},
    )
    store.add(vm)
    assert store.get(vm.uuid) == vm
    assert store.all() == [vm]


def test_names_are_unique_whatever_their_case(tmp_path: Path) -> None:
    store = Store(tmp_path)
    store.add(machine(name="Web"))
    with pytest.raises(Conflict):
        store.add(machine(name="web"))


def test_a_failed_change_writes_nothing(tmp_path: Path) -> None:
    store = Store(tmp_path)
    vm = machine()
    store.add(vm)

    def fail() -> None:
        with store.edit(vm.uuid) as edited:
            edited.notes = "lost"
            raise RuntimeError

    with pytest.raises(RuntimeError):
        fail()
    assert store.get(vm.uuid).notes == ""


@pytest.mark.parametrize("uuid", ["../secret", "00000000-0000-4000-8000-0000000000ff"])
def test_an_unknown_vm_is_not_found(tmp_path: Path, uuid: str) -> None:
    with pytest.raises(NotFound):
        Store(tmp_path).get(uuid)


def test_a_broken_file_does_not_hide_the_others(tmp_path: Path) -> None:
    store = Store(tmp_path)
    vm = machine()
    store.add(vm)
    (tmp_path / "broken.json").write_text("{")
    assert [m.uuid for m in store.all()] == [vm.uuid]


def test_secure_boot_leaves_the_variables_to_qemu(tmp_path: Path) -> None:
    vm = machine(nvram="/vm/a_VARS.json", secure_boot=True, tpm="/vm/a,b_TPM.bin")
    args = command.build(vm, ENGINE, Sockets(tmp_path, vm.uuid))
    assert blockdevs(args)["firmware"]["file"]["filename"] == str(ENGINE.secure_firmware)  # type: ignore[index]
    assert "pflash0=firmware" in args
    devices = [json.loads(args[i + 1]) for i, a in enumerate(args) if a == "-device"]
    assert {"driver": "uefi-vars-x64", "jsonfile": "/vm/a_VARS.json"} in devices
    assert {"driver": "tpm-crb", "tpmdev": "tpm"} in devices
    assert args[args.index("-tpmdev") + 1] == "libtpms,id=tpm,path=/vm/a,,b_TPM.bin"
