"""State of KVM on the host, read again at each start: a kernel or package
update can leave it unusable until the next reboot.

The usual case after a kernel update: the running kernel's modules were
removed (only the newest kernels are kept), so kvm_intel or kvm_amd cannot be
loaded any more and /dev/kvm is missing until the host restarts.
"""

from __future__ import annotations

import contextlib
import os
from pathlib import Path
from typing import Literal

from ..types import KvmProblem, KvmState

Problem = KvmProblem


def cpu_flags(cpuinfo: Path) -> set[str]:
    try:
        text = cpuinfo.read_text()
    except OSError:
        return set()
    for line in text.splitlines():
        if line.startswith("flags"):
            return set(line.partition(":")[2].split())
    return set()


def kvm_state(root: Path = Path("/"), kernel: str | None = None) -> KvmState:
    kernel = kernel or os.uname().release
    flags = cpu_flags(root / "proc" / "cpuinfo")
    vendor: Literal["intel", "amd"] | None = (
        "intel" if "vmx" in flags else "amd" if "svm" in flags else None
    )
    module = next(
        (m for m in ("kvm_intel", "kvm_amd") if (root / "sys" / "module" / m).is_dir()), None
    )
    nested = None
    if module:
        with contextlib.suppress(OSError):
            value = (root / "sys" / "module" / module / "parameters" / "nested").read_text()
            nested = value.strip() in ("Y", "1")

    dev = root / "dev" / "kvm"
    problem: Problem | None = None
    if module is None and vendor and dev.exists():
        # Built in the kernel, or /sys/module is not shown (Flatpak).
        module = "kvm_intel" if vendor == "intel" else "kvm_amd"
    if not dev.exists():
        if module is None and not (root / "lib" / "modules" / kernel).is_dir():
            problem = "reboot_needed"
        elif vendor is None:
            problem = "no_cpu_support"
        elif module is None:
            problem = "module_not_loaded"
        else:
            problem = "no_dev_kvm"
    elif root == Path("/") and not os.access(dev, os.R_OK | os.W_OK):
        problem = "dev_kvm_denied"
    return KvmState(vendor, module, problem, nested, kernel)
