"""The CPUs of a virtual machine: cores, and threads on each core."""

from __future__ import annotations

from ..errors import Invalid


def check_threads(vcpus: int, threads: int) -> None:
    if threads < 1 or vcpus % threads:
        raise Invalid("vm.bad_threads", f"{vcpus} CPUs do not make cores of {threads} threads")
