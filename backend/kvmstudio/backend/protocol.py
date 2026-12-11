"""The interface every backend implements.

A backend is a set of facets, each grouping the operations of one area
(host, VMs, hardware, snapshots, networks, storage, console, events...).
Operations are named after what the person wants, take and return plain
values (`types`), and fail with the errors of `errors`. Nothing that belongs
to the hypervisor (an XML document, a connection object) crosses this line.
"""

from __future__ import annotations

from typing import Protocol

from .capabilities import Capabilities


class Backend(Protocol):
    capabilities: Capabilities

    def close(self) -> None:
        """Release the connection to the hypervisor."""
