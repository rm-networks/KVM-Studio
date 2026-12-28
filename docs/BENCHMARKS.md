# Benchmarks

What a virtual machine made by KVM Studio costs, compared with the computer it runs on.

@RESULTS@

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
