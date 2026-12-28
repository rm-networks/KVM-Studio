# Benchmarks

What a virtual machine made by KVM Studio costs, compared with the computer it runs on.

Two machines of the CI, on 2026-12-28, with KVM Studio 1.3.1
([the run](https://github.com/rm-networks/KVM-Studio/actions/runs/52202961636)). They are virtual
machines themselves, with four threads and a disk whose speed changes from one hour to the next:
compare the columns of a table, not one table with the other. A computer of your own will give
other figures.

The VMs are those the assistant proposes: 2 CPUs, virtio disk in qcow2, NAT network, nothing tuned.
Both run Alpine Linux 3.25 with 1 GB of memory.

## Linux: Ubuntu 26.04, AMD EPYC 7763

| | Computer | Linux VM |
| --- | --- | --- |
| Calculation, 1 thread (7-Zip, MIPS) | 5773 | 4376 |
| Calculation, 2 threads | 13330 | 10030 |
| Disk, large reads | 413 MB/s | 17818 MB/s, from the memory of the computer |
| Disk, large writes | 413 MB/s | 406 MB/s |
| Disk, reads of 4 KB, 32 at a time | 19570 per second | 42871 per second, partly from the memory |
| Disk, writes of 4 KB, 32 at a time | 19392 per second | 19635 per second |
| CPU used by a VM at rest | | 1.1 % of one CPU |
| Ping to the computer | | 0.19 ms |
| Ping to another VM | | 0.31 ms |
| Transfer to another VM (iperf3) | | 20.3 Gbit/s |
| Snapshot with the memory | | none with UEFI on Ubuntu: [why](LIMITATIONS.md#virtual-machines) |

The same kind of machine with a Windows VM ([the run](https://github.com/rm-networks/KVM-Studio/actions/runs/52233427830)): Windows Server 2025
with a desktop, 2 CPUs, 4 GB of memory, SATA disk and e1000e card.

| | Computer | Windows VM |
| --- | --- | --- |
| Calculation, 1 thread (7-Zip, MIPS) | 6323 | 5293 |
| Calculation, 2 threads | 13629 | 9375 |
| Disk, large reads | 412 MB/s | 805 MB/s, partly from the memory of the computer |
| Disk, large writes | 414 MB/s | 414 MB/s |
| Disk, reads of 4 KB, 32 at a time | 19562 per second | 5014 per second |
| Disk, writes of 4 KB, 32 at a time | 19440 per second | 5375 per second |
| CPU used by the VM at rest | | 3.3 % of one CPU |
| Ping from a Linux VM | | 0.36 ms |

## Windows: Windows Server 2025, Intel Xeon Platinum 8573C

| | Computer | Linux VM |
| --- | --- | --- |
| Calculation, 1 thread (7-Zip, MIPS) | 5949 | 3722 |
| Calculation, 2 threads | 13790 | 9947 |
| Disk, large reads | 91 MB/s | 4221 MB/s, from the memory of the computer |
| Disk, large writes | 114 MB/s | 164 MB/s |
| Disk, reads of 4 KB, 32 at a time | 5262 per second | 55419 per second, from the memory |
| Disk, writes of 4 KB, 32 at a time | 479 per second | 471 per second |
| CPU used by a VM at rest | | 1.5 % of one CPU |
| Ping to the computer | | 0.74 ms |
| Ping to another VM | | 1.18 ms |
| Transfer to another VM (iperf3) | | 1.6 Gbit/s |
| Snapshot with the memory | | 6.0 s to take, 1.9 s to go back to |

## How to read them

- A VM reads through the memory of the computer: what was read or written once comes back faster
  than the disk could give it. Only the writes compare the disks: each of them is on the disk
  after 64 others at most. A VM that seems faster there met a better moment of the disk.
- In calculation, the VM keeps three quarters of the speed on Linux, and on Windows 63 % with one
  thread and 72 % with two. A VM inside a VM goes through one more translation of its memory: that
  probably counts, but it was not measured on a computer that is not a VM.
- On Windows, all the VMs of a network go through one program of KVM Studio, without a driver in
  the system: that is the price in the transfers between them.
- Windows guests and graphics are not measured yet.

## Running it again

The script is [tools/benchmark.py](../tools/benchmark.py). It makes two small Linux VMs with
the settings the assistant proposes, measures them, and deletes them. It takes about ten
minutes, `fio` and `7z`, and 15 GB of free space:

```bash
PYTHONPATH=/opt/kvm-studio/lib:/opt/kvm-studio/vendor python3 tools/benchmark.py --folder ~/bench
```

On Windows, with the Python of the installation:

```powershell
& "C:\Program Files\KVM Studio\python\python.exe" tools\benchmark.py --folder C:\bench --fio "C:\Program Files\fio\fio.exe" --sevenzip "C:\Program Files\7-Zip\7z.exe"
```

With `--windows-iso` (the evaluation of Windows Server) and `--virtio-iso`, it installs and measures
a Windows Server instead, which takes an hour. Close everything else first.

The CI does the same on two of its machines when the message of a commit holds the word
"benchmark": the figures above come from there, and the log of the run is public.
