# Windows guests

This page is about Windows inside a VM, on a Linux host. To run KVM Studio on
Windows, see [WINDOWS.md](WINDOWS.md).

Settings that matter for a responsive Windows VM, what KVM Studio sets for new
VMs, and how to check an existing one. Since 1.1.4, telling an existing VM what
it runs, in Settings > Options > General, applies the enlightenments and the
clock of that system at its next start; the rest of this page is still manual.

Status: Windows 11 24H2 and Windows Server 2025 install and run, and Windows 10 runs,
with the settings below. What each setting brings was not measured on a
Windows guest by the project; the procedure at the end of this page is how to
do it.

## What a new Windows VM gets

The assistant's Windows 10, Windows 11 and Windows Server profiles produce:

| Area | Setting |
|---|---|
| CPU | `host-passthrough` |
| Clock | `localtime`; `rtc` catchup, `pit` delay, `hpet` off, `hypervclock` on |
| Hyper-V enlightenments | relaxed, vapic, spinlocks (8191), vpindex, runtime, synic, stimer, reset, frequencies, tlbflush, ipi |
| Pointer | USB tablet (absolute), and the mouse of the QEMU vdagent channel once the guest tools run |
| Disk | SATA, so that Windows setup finds it without drivers |
| Network | e1000e, same reason |
| Display | `virtio` since 1.2.5, `bochs` before |
| Firmware | UEFI; Secure Boot for 11 and Server, TPM 2.0 for 11 |

Since 1.1.3, `tlbflush` and `ipi` are added: Windows then flushes the TLB of
other vCPUs and sends them interrupts with a hypercall instead of exits the
hypervisor has to emulate, which matters more as the vCPU count grows.

### Compared with virt-install

`virt-install --print-xml` (virt-install 5.1, libvirt 12.6, QEMU 11.1) for
`--osinfo win10`, `win11` and `win2k22` gives the same CPU mode, clock, timers,
tablet and e1000e card. Differences:

| Setting | virt-install | KVM Studio | Note |
|---|---|---|---|
| `tlbflush`, `ipi` | on | on since 1.1.3 | |
| `evmcs` | on | off | Intel hosts only; helps when Windows runs Hyper-V itself (VBS, WSL 2). Not set by default because it depends on the host CPU. |
| `avic` | on | off | AMD hosts only. Same reason. |
| `reset` | off | on | Lets Windows reset the VM through Hyper-V; harmless. |
| Video | `bochs` (11), `vga` (10, 2022) | `virtio` since 1.2.5 | See below. |
| CPU topology | none | one socket since 1.2.9 | See below. |

## Graphics card

With `bochs`, QEMU reads the memory of the screen while Windows writes in it: a window
moved fast shows cut in two, half at its old place. With `virtio` and its driver, Windows
hands over whole pictures. Measured on Windows 10 with a window in constant movement, at
the output of QEMU: 67 to 69 % of the pictures were cut with `bochs`, 3 % with `virtio`,
at the same rate (about 30 pictures a second).

The driver comes with the guest tools of KVM Studio. Without it, Windows starts and shows
its screen through its basic driver. A VM made before 1.2.5 keeps its card: with the VM
off, change it in Settings > Options > General > Graphics card, after the guest tools are
installed.

On Linux, the list also has the other cards of QEMU, for systems that have no driver for these two:
VGA, QXL, SVGA II and Cirrus. "None" is for a VM that shows its picture on a card given to it.

### The pointer

The virtio driver lets Windows draw its pointer inside the picture, where it follows the hand a
moment late. It can hand it over instead, and the arrow is then the one of the console, with no delay.
In the VM, in a PowerShell opened as administrator, then restart Windows:

```powershell
Get-ChildItem 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}' -EA 0 |
  Where-Object { $_.GetValue('DriverDesc') -like '*VirtIO GPU*' } |
  ForEach-Object { Set-ItemProperty $_.PSPath HWCursor 1 }
```

The driver leaves it off, and so does KVM Studio, for one reason: it only hands over pointers in
color. Over a text, Windows still draws its own, and the last arrow stays beside it. `0` goes back.

## CPU: sockets, cores and threads

Windows 10 and 11 limit the sockets they use: one for Home, two for Pro and
Education. Without a `<topology>` element, libvirt gives one socket per CPU, and
a Pro VM with four CPUs then runs on two of them. Windows Server editions accept
more sockets.

A VM made since 1.2.9 has a single socket, with the cores and the threads chosen
in Settings > CPU. For an older one, Task Manager > Performance > CPU shows
"Sockets" in Windows. If there are more than the edition uses, change the number
of cores or of threads in Settings > CPU, with the VM off, then put it back:
KVM Studio writes the topology with every change of the CPUs.

Threads per core: 1 suits most VMs. 2 makes sense when the VM should see the
CPU as this computer has it, for a program licensed by core for example. It does
not make the VM faster: one CPU of the VM is one thread of the host either way.
On an AMD host, KVM Studio adds the `topoext` function the guest needs to see
the threads.

## Recommended for an existing Windows VM

1. In Settings > Options > General, set the guest system to the Windows edition
   the VM runs. KVM Studio then writes the full list of enlightenments above,
   `localtime` and the `hypervclock` timer, which take effect at the next start.
   A VM created before 1.1.3, or created without its system being recognised,
   has none of them; the symptom is a VM that keeps its CPUs busy while
   the guest does nothing, and a clock off by the time zone.

   Check what was written:

   ```bash
   virsh -c qemu:///system dumpxml <vm> | grep -E "hyperv|offset=|tlbflush|ipi"
   ```

   The disk bus, the network card model and the video model are left as they
   are: changing them under an installed system stops it from starting.
2. With the VM powered off, `virsh -c qemu:///system edit <vm>`, on an Intel
   host with Hyper-V features turned on in Windows (VBS, WSL 2), `<evmcs
   state='on'/>` can be added under `<hyperv>`; on an AMD host, `<avic
   state='on'/>`. Both depend on the host CPU, so KVM Studio does not set them.
3. A single socket, as above, for a client edition with more sockets than it uses.
4. After the guest tools (VM > Install Guest Tools), the virtio disk and
   network drivers are installed; moving the system disk to VirtIO is a
   separate, manual step not covered here.

Check that libvirt kept the topology:

```bash
virsh -c qemu:///system dumpxml <vm> | grep -E "topology"
```

## When this computer is itself a virtual machine

Windows 11 24H2 and Windows Server 2025 can then freeze, CPUs busy and disk idle,
during their installation or later. Look at the clock this computer uses:

```bash
cat /sys/devices/system/clocksource/clocksource0/current_clocksource
```

With `tsc`, the case of most real computers, Windows reads the time straight from the
CPU. With `kvm-clock`, it asks the hypervisor each time: 56,000 times a second were
measured on a frozen VM, and it has no time left for the rest. Until the next start of
this computer, this changes the clock, if `available_clocksource`, next to it, lists `tsc`:

```bash
echo tsc | sudo tee /sys/devices/system/clocksource/clocksource0/current_clocksource
```

Then reset the frozen VM: Windows chooses its clock when it starts. In the test, the
readings went down to none, and Windows started in about a minute.

## What was measured

KVM Studio does not draw the guest picture: QEMU's VNC server does, and the
console relays it to noVNC. What KVM Studio adds was measured on a Linux guest
(Debian 13, Plasma), in a nested VM, by the same VNC client connected straight
to QEMU through libvirt, then through the console relay (web mode, 127.0.0.1),
40 key presses each, time from the key to the first screen update:

| Path | Median | 90th percentile |
|---|---|---|
| QEMU VNC, direct | 82.3 ms | 83.0 ms |
| Console relay, 1.1.1 | 84.7 ms | 85.5 ms |
| Console relay, 1.1.2 | 84.7 ms | 85.9 ms |
| Console relay, 1.1.3 | 84.7 ms | 85.1 ms |
| Console relay, WebSocket compression off | 84.4 ms | 84.9 ms |

The relay adds about 2.5 ms; the WebSocket compression about 0.3 ms. The
update rate with on-screen activity was the same direct and through the relay.
Since 1.3.7, the console asks QEMU to look at the screen again after each key, click or move. QEMU
looked once when the key arrived, too early for the guest, then waited 80 ms. In a browser, 12 key
presses on a VM that only writes what it receives, median from the key to the picture:

| Console | Before | 1.3.7 |
|---|---|---|
| VM of this computer | 88 ms | 35 ms |
| VM of a Windows computer, over the network | 88 ms | 37 ms |
| VM of Proxmox VE, over the network | 91 ms | 39 ms |
| VM of ESXi, over the network | 26 ms | unchanged |

QEMU draws at most 33 pictures a second: that limit is its own.

The remaining time is QEMU's update cycle and the guest itself. Absolute values
from a nested VM say nothing about a laptop: compare on the same machine.

## Measuring on a Windows VM

On the host, with the VM running, the same steps before and after a change:

1. Window mode, then web mode (Firefox and a Chromium-based browser), same VM,
   same window size. Move a window in circles for 10 s, scroll a long page,
   type in Notepad; note what feels slower.
2. Frame rate seen by the page: in a Chromium-based browser, DevTools > More
   tools > Rendering > Frame rendering stats. For window mode, start it with
   `QTWEBENGINE_REMOTE_DEBUGGING=127.0.0.1:9223 kvm-studio --mode desktop` and
   open `http://127.0.0.1:9223` in a Chromium-based browser to get the same
   DevTools.
3. VM exits, which the enlightenments reduce, over 30 s of the same activity:

   ```bash
   sudo perf kvm stat record -p $(pgrep -f 'guest=CLT-W10') -o /tmp/kvm.data sleep 30
   ```

   ```bash
   sudo perf kvm stat report -i /tmp/kvm.data | head -20
   ```

4. CPU used by QEMU for the same activity:

   ```bash
   top -b -d 5 -n 6 -p $(pgrep -f 'guest=CLT-W10') | grep qemu
   ```

Report the values with the host CPU model, the Windows edition and version, the
vCPU count and topology, the display model and the KVM Studio version.
