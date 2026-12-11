"""FastAPI application: JSON API under /api, built frontend everywhere else."""

from __future__ import annotations

import asyncio
import contextlib
import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import cast

import libvirt
from fastapi import APIRouter, Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import APP_NAME, __version__
from .api import (
    auth,
    clone,
    create,
    display,
    files,
    guest,
    hardware,
    isos,
    library,
    networks,
    options,
    preferences,
    scan,
    session,
    setup,
    snapshots,
    system,
    uninstall,
    usb,
    vms,
)
from .api import sharing as sharing_api
from .auth.peer import LocalUserCheck
from .auth.roles import HostCheck, require_access
from .auth.roles import Sharing as LanSharing
from .auth.token import LinkCodes
from .backend import Backend, BackendError
from .backend.errors import native_types
from .backend.linux import options as vm_options
from .backend.linux.connection import LibvirtConnection
from .backend.select import as_backend
from .config import Config, default_config_path, load_config
from .console.serial import SerialOpener, open_libvirt_serial, serial_console
from .console.vnc import ConsoleOpener, open_vnc_socket, vnc_console
from .context import AppContext, Mode
from .errors import (
    ApiError,
    ApiException,
    api_exception_handler,
    backend_error_handler,
    validation_error_handler,
)
from .events import EventHub, events_socket
from .frontend import find_frontend_dir
from .limits import BodyLimit, SocketLimit, SocketOrigin
from .security_headers import SecurityHeaders
from .services import host_memory, vm_view
from .services.tasks import TaskRegistry

# Only loopback names are accepted, which defeats DNS rebinding.
_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    401: {"model": ApiError},
    403: {"model": ApiError},
    404: {"model": ApiError},
    409: {"model": ApiError},
    500: {"model": ApiError},
    503: {"model": ApiError},
}


def create_app(
    config: Config,
    conn: Backend | LibvirtConnection,
    token: str,
    mode: Mode,
    frontend_dir: Path | None = None,
    open_console: ConsoleOpener = open_vnc_socket,
    open_serial: SerialOpener = open_libvirt_serial,
    config_path: Path | None = None,
    on_restart: Callable[[], None] | None = None,
    sharing: LanSharing | None = None,
    api_schema: bool = False,
) -> FastAPI:
    backend = as_backend(conn)
    # Until every route speaks to the backend, the ones not moved yet use its connection.
    conn = cast(LibvirtConnection, getattr(backend, "conn", None))

    def describe(uuid: str) -> dict[str, object] | None:
        # Read the config at call time: Preferences may have replaced it.
        entry = vm_view.one_vm(backend, app.state.context.config, uuid)
        return entry.as_dict() if entry else None

    # A VM installed from a CD placed first comes up on its disk after the reboot.
    hub = EventHub(
        conn, describe, on_reboot=lambda uuid: vm_options.after_install_reboot(conn, uuid)
    )

    async def watch_memory() -> None:
        watch = host_memory.MemoryWatch()
        while True:
            await asyncio.sleep(host_memory.CHECK_INTERVAL)
            gb = app.state.context.config.memory.limit_gb
            limit = host_memory.gib_to_bytes(gb) if gb else None
            if limit is None:
                watch.check(0, None)
                continue
            try:
                used = await run_in_threadpool(conn.run, host_memory.used_by_vms)
            except libvirt.libvirtError:
                continue
            if watch.check(used, limit):
                hub.broadcast({"type": "memory.over", "used": used, "limit": limit})

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await hub.start()
        memory = asyncio.create_task(watch_memory())
        yield
        memory.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await memory
        await hub.stop()

    app = FastAPI(
        title=APP_NAME,
        version=__version__,
        docs_url=None,
        redoc_url=None,
        # The schema is served in development only (kvm-studio --reload).
        openapi_url="/openapi.json" if api_schema else None,
        lifespan=lifespan,
    )
    app.state.events = hub
    app.state.tasks = TaskRegistry()
    # Open console connections by VM uuid (shared console, F-104).
    app.state.viewers = {}
    # Set by the shell that started us; tests and --reload have none.
    app.state.on_restart = on_restart
    app.state.context = AppContext(
        config=config,
        backend=backend,
        conn=conn,
        token=token,
        mode=mode,
        open_console=open_console,
        open_serial=open_serial,
        config_path=config_path,
        sharing=sharing,
    )
    app.state.link_codes = LinkCodes()
    app.add_middleware(SocketLimit)
    app.add_middleware(SocketOrigin)
    app.add_middleware(BodyLimit)
    app.add_middleware(HostCheck)
    # Another account of this computer gets nothing, token or not.
    app.add_middleware(LocalUserCheck)
    # Outermost, for every answer, refusals included.
    app.add_middleware(SecurityHeaders, window=mode == "desktop")
    app.add_exception_handler(BackendError, backend_error_handler)
    for native in native_types():
        app.add_exception_handler(native, backend_error_handler)
    app.add_exception_handler(ApiException, api_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)

    public = APIRouter(prefix="/api")
    public.add_api_route("/health", system.health, methods=["GET"], tags=["system"])
    public.include_router(auth.router)

    private = APIRouter(
        prefix="/api", dependencies=[Depends(require_access)], responses=_ERROR_RESPONSES
    )
    private.add_api_route("/info", system.info, methods=["GET"], tags=["system"])
    private.add_api_route(
        "/restart", system.restart, methods=["POST"], status_code=202, tags=["system"]
    )
    private.include_router(create.router)
    private.include_router(clone.router)
    private.include_router(vms.router)
    private.include_router(library.router)
    private.include_router(networks.router)
    private.include_router(preferences.router)
    private.include_router(display.router)
    private.include_router(hardware.router)
    private.include_router(options.router)
    private.include_router(session.router)
    private.include_router(snapshots.router)
    private.include_router(guest.router)
    private.include_router(isos.router)
    private.include_router(files.router)
    private.include_router(scan.router)
    private.include_router(setup.router)
    private.include_router(sharing_api.router)
    private.include_router(uninstall.router)
    private.include_router(usb.router)

    app.include_router(public)
    app.include_router(private)
    # WebSockets check the token themselves (see console.vnc).
    app.add_api_websocket_route("/api/vms/{uuid}/console", vnc_console)
    app.add_api_websocket_route("/api/vms/{uuid}/serial", serial_console)
    app.add_api_websocket_route("/ws/events", events_socket)

    if frontend_dir is not None:
        app.mount("/", StaticFiles(directory=frontend_dir, html=True), name="frontend")
    else:

        @app.get("/", include_in_schema=False)
        def frontend_missing() -> PlainTextResponse:
            return PlainTextResponse(
                "The frontend is not built. Run `npm run build` in frontend/.", status_code=503
            )

    return app


def create_app_from_env() -> FastAPI:
    """Factory used by `kvm-studio --mode web --reload`, which re-imports the app."""
    config_path = os.environ.get("KVMSTUDIO_CONFIG")
    config = load_config(Path(config_path) if config_path else None)
    return create_app(
        config,
        LibvirtConnection(config.libvirt.uri),
        token=os.environ["KVMSTUDIO_TOKEN"],
        mode="web",
        frontend_dir=find_frontend_dir(),
        config_path=Path(config_path) if config_path else default_config_path(),
        api_schema=True,
    )
