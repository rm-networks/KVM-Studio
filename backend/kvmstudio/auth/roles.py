"""Who calls: the owner (session token, from this computer) or a guest (LAN sharing).

The owner holds the token printed or handed to the window, and only from a
loopback address. A guest holds a session cookie opened by the password of an
account, only on the HTTPS listener of LAN sharing. A guest manages VMs but not
the host: the routes below answer 403 to a guest, whatever the interface shows
(F-102, docs/ARCHITECTURE.md). A viewer is a guest who changes nothing: only what
reads is left, and the consoles pass nothing on to the VM.

An account may be kept to some VMs. Then the rule is the other way round: only the
routes named here answer, for these VMs, and the lists and events name no other.
"""

from __future__ import annotations

import ipaddress
import re
import secrets
from dataclasses import dataclass
from typing import Literal

from fastapi import Request
from starlette.requests import HTTPConnection
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from ..backend.types import BRIDGE_PREFIX
from ..context import get_context
from ..errors import ApiException
from .guest import COOKIE, GuestSessions, LoginLimiter, Session

Role = Literal["owner", "guest", "viewer"]

# (methods, path) a guest never reaches. None: every method.
GUEST_FORBIDDEN: list[tuple[frozenset[str] | None, re.Pattern[str]]] = [
    # Preferences, ISO libraries included, and LAN sharing.
    (None, re.compile(r"^/api/preferences(/.*)?$")),
    (None, re.compile(r"^/api/sharing(/.*)?$")),
    # The network editor: only the list stays, to pick a network for a card.
    (None, re.compile(r"^/api/networks/.+$")),
    (frozenset({"POST", "PUT", "PATCH", "DELETE"}), re.compile(r"^/api/networks$")),
    # Access rights on the ISO libraries go through the root helper.
    (None, re.compile(r"^/api/isos/access/fix$")),
    # The host itself: first run, uninstall, restart, closing actions.
    (None, re.compile(r"^/api/setup(/.*)?$")),
    (None, re.compile(r"^/api/uninstall(/.*)?$")),
    (None, re.compile(r"^/api/updates(/.*)?$")),
    (None, re.compile(r"^/api/diagnostics(/.*)?$")),
    # A plugin has every right of the account.
    (None, re.compile(r"^/api/plugins(/.*)?$")),
    # A script is the administrator of the guest it runs in.
    (None, re.compile(r"^/api/scripts(/.*)?$")),
    # Runs a command in the guest, as the system.
    (None, re.compile(r"^/api/vms/[^/]+/blue-screens$")),
    (None, re.compile(r"^/api/restart$")),
    (None, re.compile(r"^/api/session(/.*)?$")),
    # Importing copies disks from outside the KVM-Studio root (F-103), and so
    # does a folder scan, which also reads folders anywhere.
    (None, re.compile(r"^/api/vms/[^/]+/import$")),
    (None, re.compile(r"^/api/scan(/.*)?$")),
    # Host USB devices: the owner connects them, a guest uses what is connected.
    (None, re.compile(r"^/api/usb$")),
    (None, re.compile(r"^/api/vms/[^/]+/usb(/.*)?$")),
    # Its PCI devices and folders, for the same reason.
    (None, re.compile(r"^/api/pci$")),
    (None, re.compile(r"^/api/vms/[^/]+/passthrough(/.*)?$")),
    # Files between a VM and the disks of the host.
    (None, re.compile(r"^/api/vms/[^/]+/files(/.*)?$")),
    # A whole folder started at once takes the memory of the host.
    (None, re.compile(r"^/api/labs(/.*)?$")),
    # What the owner has read in the interface.
    (None, re.compile(r"^/api/tutorials(/.*)?$")),
    # Snapshots taken forever fill the disk of the host.
    (frozenset({"PUT"}), re.compile(r"^/api/vms/[^/]+/auto-snapshots$")),
    # An import reads anywhere on the host.
    (None, re.compile(r"^/api/import(/.*)?$")),
    # So do backups, which also read and remove them there.
    (None, re.compile(r"^/api/vms/[^/]+/backups(/.*)?$")),
    # An export writes anywhere on the host.
    (None, re.compile(r"^/api/vms/[^/]+/export$")),
    # Proxmox VE servers: the owner's accounts on other computers.
    (None, re.compile(r"^/api/(pve|esxi)(/.*)?$")),
    # Other KVM Studio, for the same reason: a guest does not hop through this one.
    (None, re.compile(r"^/api/peers(/.*)?$")),
    (None, re.compile(r"^/api/server-folders(/.*)?$")),
    # An installation reads and writes beside the VMs, with an account of its own.
    (None, re.compile(r"^/api/easy-install(/.*)?$")),
    # Copies that were cut, with the folders and servers they were asked for.
    (None, re.compile(r"^/api/copies(/.*)?$")),
    # What everyone did, and the operations of everyone.
    (None, re.compile(r"^/api/activity$")),
    (None, re.compile(r"^/api/keyring$")),
    (None, re.compile(r"^/api/tasks$")),
    # How busy the host is.
    (None, re.compile(r"^/api/host/usage$")),
    # The host's file manager, on the host's screen.
    (None, re.compile(r"^/api/library/folders/open$")),
]


# What an account kept to some VMs reaches: to read, then of each of its VMs.
_LIMITED_READS = re.compile(
    r"^/api/(info|profiles|profiles/guess|host|host/summary|networks|isos|isos/access"
    r"|library|vms|tasks/[^/]+)$"
)
_LIMITED_CANCEL = re.compile(r"^/api/tasks/[^/]+/cancel$")
_LIMITED_VM = re.compile(
    r"^/api/vms/[^/]+/(power/[^/]+|display(/.+)?|hardware(/.+)?|notes|nics(/.+)?|cdroms(/.+)?"
    r"|disks(/.+)?|disks-folder|options|snapshots(/.+)?|lost-snapshots|auto-snapshots"
    r"|guest-tools(/.+)?|agent|linked-clones)$"
)


def limited_allows(method: str, path: str) -> bool:
    """Whether an account kept to some VMs reaches this route, for a VM it was given."""
    if method.upper() == "GET" and _LIMITED_READS.match(path):
        return True
    if method.upper() == "POST" and _LIMITED_CANCEL.match(path):
        return True
    return _LIMITED_VM.match(path) is not None


def guest_forbidden(method: str, path: str) -> bool:
    return any(
        (methods is None or method.upper() in methods) and pattern.match(path)
        for methods, pattern in GUEST_FORBIDDEN
    )


@dataclass(slots=True)
class Sharing:
    """LAN sharing state of a running backend."""

    https_port: int
    sessions: GuestSessions
    limiter: LoginLimiter
    fingerprint: str = ""
    firewall: str | None = None


def is_loopback(conn: HTTPConnection) -> bool:
    host = conn.client.host if conn.client else ""
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "testclient"  # Starlette's test client


def on_lan_listener(conn: HTTPConnection) -> bool:
    sharing = get_context(conn).sharing
    server = conn.scope.get("server") or ("", 0)
    return sharing is not None and server[1] == sharing.https_port


def bearer_ok(conn: HTTPConnection) -> bool:
    expected = get_context(conn).token
    scheme, _, given = conn.headers.get("authorization", "").partition(" ")
    return scheme.lower() == "bearer" and secrets.compare_digest(given.encode(), expected.encode())


def guest_session(conn: HTTPConnection) -> Session | None:
    sharing = get_context(conn).sharing
    if sharing is None or not on_lan_listener(conn):
        return None
    return sharing.sessions.touch(conn.cookies.get(COOKIE))


def role_of(conn: HTTPConnection, *, token_ok: bool) -> Role | None:
    # The owner's token is only good from this computer.
    if token_ok and is_loopback(conn):
        return "owner"
    session = guest_session(conn)
    if session is None:
        return None
    state = conn.scope.setdefault("state", {})
    state["account"] = session.account  # for the activity log
    state["vms"] = session.vms
    return session.role


def only_vms(conn: HTTPConnection) -> frozenset[str] | None:
    """The VMs the caller is kept to; None for all of them."""
    kept: frozenset[str] | None = conn.scope.get("state", {}).get("vms")
    return kept


def reaches(conn: HTTPConnection, uuid: str) -> bool:
    kept = only_vms(conn)
    return kept is None or uuid in kept


def require_access(request: Request) -> None:
    role = role_of(request, token_ok=bearer_ok(request))
    if role is None:
        raise ApiException(401, "auth.invalid_token", "Missing or invalid session token")
    request.state.role = role  # known to the activity log even when refused
    if role != "owner" and guest_forbidden(request.method, request.url.path):
        raise ApiException(403, "auth.guest_forbidden", "Kept for the owner of the computer")
    if role == "viewer" and request.method not in ("GET", "HEAD"):
        raise ApiException(403, "auth.viewer_forbidden", "This account only looks")
    if only_vms(request) is not None:
        if not limited_allows(request.method, request.url.path):
            raise ApiException(403, "auth.limited", "This account only uses the VMs it was given")
        uuid = request.path_params.get("uuid")
        if uuid is not None and not reaches(request, uuid):
            raise ApiException(404, "libvirt.no_domain", f"no virtual machine {uuid}")


def socket_role(websocket: HTTPConnection) -> Role | None:
    """WebSockets carry the owner's token as a subprotocol; guests their cookie."""
    from .token import token_in_subprotocols

    ctx = get_context(websocket)
    token_ok = token_in_subprotocols(websocket.scope.get("subprotocols", []), ctx.token)
    return role_of(websocket, token_ok=token_ok)


LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost"})


class HostCheck:
    """The loopback listener only answers to loopback names (DNS rebinding);
    the LAN listener answers whatever name or address the guests use."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket"):
            conn = HTTPConnection(scope)
            host = conn.headers.get("host", "").rsplit(":", 1)[0].strip("[]")
            if host not in LOOPBACK_HOSTS and not on_lan_listener(conn):
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 4400})
                    return
                response = PlainTextResponse("Invalid host header", status_code=400)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


def check_guest_networks(request: Request, names: list[str | None]) -> None:
    """A guest plugs VM cards into KVM Studio's own kvmnet networks only."""
    if getattr(request.state, "role", "owner") == "owner":
        return
    known = get_context(request).backend.networks.bridges()
    for name in names:
        if name is not None and not known.get(name, "").startswith(BRIDGE_PREFIX):
            raise ApiException(
                403, "auth.guest_network", f"A sharing account only uses kvmnet networks: {name}"
            )
