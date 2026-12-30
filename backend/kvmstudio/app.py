"""FastAPI application: JSON API under /api, built frontend everywhere else."""

from __future__ import annotations

import asyncio
import functools
import logging
import os
import threading
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.routing import BaseRoute

from . import APP_NAME, __version__, plugin_pages
from .activity_log import ActivityLog
from .api import (
    activity as activity_api,
)
from .api import (
    auth,
    clone,
    copies,
    create,
    diagnostics,
    display,
    easy_install,
    esxi,
    export,
    files,
    guest,
    handover,
    hardware,
    imports,
    isos,
    keyring,
    labs,
    library,
    networks,
    options,
    passthrough,
    peers,
    plugins,
    preferences,
    pve,
    pve_access,
    pve_backups,
    pve_hardware,
    pve_node,
    scan,
    scripts,
    server_folders,
    session,
    setup,
    snapshots,
    system,
    tutorials,
    uninstall,
    updates,
    usb,
    vms,
)
from .api import backups as backups_api
from .api import sharing as sharing_api
from .auth.peer import LocalUserCheck
from .auth.roles import HostCheck, require_access
from .auth.roles import Sharing as LanSharing
from .auth.token import LinkCodes
from .backend import Backend, BackendError
from .backend.common import os_errors
from .backend.errors import native_types
from .backend.events import VmEvent
from .backend.select import as_backend, open_backend
from .config import Config, default_config_path, load_config
from .console.serial import SerialOpener, open_serial, serial_console
from .console.vnc import ConsoleOpener, open_console, vnc_console
from .context import AppContext, Mode
from .errors import (
    ApiError,
    ApiException,
    api_exception_handler,
    backend_error_handler,
    internal_error_handler,
    validation_error_handler,
)
from .esxi.servers import EsxiServers
from .events import EventHub, events_socket
from .frontend import find_frontend_dir
from .limits import BodyLimit, SocketLimit, SocketOrigin, SocketSession
from .peers.console import peer_serial, peer_vnc
from .peers.peers import Peers
from .pve.console import esxi_console, pve_console
from .pve.pdm import PdmServers
from .pve.servers import Servers
from .pve.vms import ConsoleTickets
from .security_headers import SecurityHeaders
from .services import auto_snapshots, memory_watch, scheduled, unfinished, vm_view
from .services import easy_install as installs
from .services.activity import Activity, Entry
from .services.handover import Handovers
from .services.plugins import Plugins
from .services.scheduled import Scheduler
from .services.scripts import Scripts
from .services.tasks import TaskRegistry
from .services.updates import Updates

log = logging.getLogger(__name__)
# How often it is looked up whether a day went by since the last question.
UPDATE_LOOK_S = 60.0
# Only loopback names are accepted, which defeats DNS rebinding.
_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    401: {"model": ApiError},
    403: {"model": ApiError},
    404: {"model": ApiError},
    409: {"model": ApiError},
    500: {"model": ApiError},
    503: {"model": ApiError},
}


@functools.cache
def _routes() -> list[BaseRoute]:
    """The JSON API. Its models are worked out once, which takes most of a second."""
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
    private.include_router(activity_api.router)
    private.include_router(create.router)
    private.include_router(clone.router)
    private.include_router(copies.router)
    private.include_router(vms.router)
    private.include_router(export.router)
    private.include_router(imports.router)
    private.include_router(backups_api.router)
    private.include_router(handover.router)
    private.include_router(keyring.router)
    private.include_router(labs.router)
    private.include_router(tutorials.router)
    private.include_router(library.router)
    private.include_router(networks.router)
    private.include_router(preferences.router)
    private.include_router(peers.router)
    private.include_router(pve.router)
    private.include_router(esxi.router)
    private.include_router(pve_node.router)
    private.include_router(pve_access.router)
    private.include_router(pve_backups.router)
    private.include_router(pve_hardware.router)
    private.include_router(display.router)
    private.include_router(easy_install.router)
    private.include_router(hardware.router)
    private.include_router(options.router)
    private.include_router(session.router)
    private.include_router(snapshots.router)
    private.include_router(guest.router)
    private.include_router(isos.router)
    private.include_router(files.router)
    private.include_router(scan.router)
    private.include_router(server_folders.router)
    private.include_router(setup.router)
    private.include_router(sharing_api.router)
    private.include_router(uninstall.router)
    private.include_router(updates.router)
    private.include_router(diagnostics.router)
    private.include_router(scripts.router)
    private.include_router(plugins.router)
    private.include_router(usb.router)
    private.include_router(passthrough.router)

    api = APIRouter()
    api.include_router(public)
    api.include_router(private)
    return api.routes


def attempt(work: Callable[[], object]) -> None:
    """Something done on the side: what it runs into never stops the rest."""
    try:
        work()
    except (BackendError, OSError):
        pass  # a server or a disk that does not answer now
    except Exception:
        log.exception("in %s", getattr(work, "__name__", work))


async def again(work: Callable[[], object], pause: float) -> None:
    """Do it from time to time, for as long as the application is open."""
    while True:
        await asyncio.sleep(pause)
        await run_in_threadpool(attempt, work)


def create_app(
    config: Config,
    # The backend; anything select.as_backend takes (a libvirt connection, in tests).
    conn: Backend | object,
    token: str,
    mode: Mode,
    frontend_dir: Path | None = None,
    open_console: ConsoleOpener = open_console,
    open_serial: SerialOpener = open_serial,
    config_path: Path | None = None,
    on_restart: Callable[[], None] | None = None,
    sharing: LanSharing | None = None,
    sharing_problem: str | None = None,
    api_schema: bool = False,
) -> FastAPI:
    backend = as_backend(conn)

    def describe(uuid: str) -> dict[str, object] | None:
        # Read the config at call time: Preferences may have replaced it.
        entry = vm_view.one_vm(backend, app.state.context.config, uuid)
        if entry is None:
            return None
        return {**entry.as_dict(), "lock": app.state.tasks.busy().get(uuid, "")}

    # A VM installed from a CD placed first comes up on its disk after the reboot.
    hub = EventHub(backend, describe, on_reboot=backend.options.after_reboot)

    def finish_installs() -> None:
        installs.finish(
            backend,
            app.state.context.config,
            lambda uuid: hub.vm_event(VmEvent(uuid, "changed")),
        )

    watch = memory_watch.MemoryWatch()

    def watch_memory() -> None:
        gb = app.state.context.config.memory.limit_gb
        limit = memory_watch.gib_to_bytes(gb) if gb else None
        used = backend.host.memory_used_by_vms() if limit is not None else 0
        if watch.check(used, limit):
            hub.broadcast({"type": "memory.over", "used": used, "limit": limit})

    scheduler: Scheduler | None = None

    def keep_schedules() -> None:
        nonlocal scheduler
        if scheduled.turn.take():
            # Made once it is our turn: it reads what the one before knew.
            scheduler = scheduler or Scheduler(
                backend,
                lambda: app.state.context.config,
                app.state.tasks,
                app.state.activity,
                lambda uuid: hub.broadcast({"type": "snapshots.changed", "uuid": uuid}),
            )
            scheduler.start_due()
        app.state.handovers.purge()

    def look_for_update() -> None:
        if app.state.context.config.updates.check:
            app.state.updates.check_if_due()

    def clean_up() -> None:
        for path in unfinished.clean_here(backend):
            app.state.activity.add(Entry(time.time(), "cleanup", "auto", str(path)))

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await hub.start()
        # On its own: closing at once does not wait for the network.
        threading.Thread(target=attempt, args=(look_for_update,), daemon=True).start()
        watching = [
            asyncio.create_task(again(work, pause))
            for work, pause in (
                (watch_memory, memory_watch.CHECK_INTERVAL),
                (keep_schedules, auto_snapshots.CHECK_S),
                (finish_installs, installs.CHECK_S),
                (look_for_update, UPDATE_LOOK_S),
            )
        ]
        starting = [
            asyncio.create_task(run_in_threadpool(attempt, work))
            for work in (
                clean_up,
                functools.partial(scheduled.arrange, backend),
                app.state.plugins.load_allowed,
            )
        ]
        yield
        await asyncio.gather(*starting)
        for task in watching:
            task.cancel()
        await asyncio.gather(*watching, return_exceptions=True)
        await hub.stop()
        await run_in_threadpool(app.state.handovers.close_all)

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
    app.state.activity = Activity()
    app.state.tasks = TaskRegistry(
        app.state.activity, lambda: hub.broadcast({"type": "library.changed"})
    )
    app.state.updates = Updates()
    app.state.scripts = Scripts()
    app.state.plugins = Plugins()
    app.state.pdm_servers = PdmServers()
    app.state.pve_servers = Servers(app.state.pdm_servers)
    app.state.esxi_servers = EsxiServers()
    app.state.pve_tickets = ConsoleTickets()
    # Open console connections by VM uuid (shared console, F-104).
    app.state.viewers = {}
    # Set by the shell that started us; tests and --reload have none.
    app.state.on_restart = on_restart
    app.state.context = AppContext(
        config=config,
        backend=backend,
        token=token,
        mode=mode,
        open_console=open_console,
        open_serial=open_serial,
        config_path=config_path,
        sharing=sharing,
        sharing_problem=sharing_problem,
    )
    app.state.peers = Peers()
    app.state.handovers = Handovers()
    app.state.link_codes = LinkCodes()
    app.add_middleware(ActivityLog)
    app.add_middleware(SocketSession)
    app.add_middleware(SocketLimit)
    app.add_middleware(SocketOrigin)
    app.add_middleware(BodyLimit)
    app.add_middleware(HostCheck)
    # Another account of this computer gets nothing, token or not.
    app.add_middleware(LocalUserCheck)
    # Outermost, for every answer, refusals included.
    app.add_middleware(SecurityHeaders, window=mode == "desktop")
    os_errors.register()
    app.add_exception_handler(BackendError, backend_error_handler)
    for native in native_types():
        app.add_exception_handler(native, backend_error_handler)
    app.add_exception_handler(Exception, internal_error_handler)
    app.add_exception_handler(ApiException, api_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)

    app.router.routes.extend(_routes())
    # WebSockets check the token themselves (see console.vnc).
    app.add_api_websocket_route("/api/vms/{uuid}/console", vnc_console)
    app.add_api_websocket_route("/api/vms/{uuid}/serial", serial_console)
    app.add_api_websocket_route("/api/pve/servers/{server_id}/console", pve_console)
    app.add_api_websocket_route("/api/esxi/servers/{server_id}/console", esxi_console)
    app.add_api_websocket_route("/api/peers/{peer_id}/api/vms/{uuid}/console", peer_vnc)
    app.add_api_websocket_route("/api/peers/{peer_id}/api/vms/{uuid}/serial", peer_serial)
    app.add_api_websocket_route("/ws/events", events_socket)

    app.include_router(plugin_pages.router)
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
        open_backend(config),
        token=os.environ["KVMSTUDIO_TOKEN"],
        mode="web",
        frontend_dir=find_frontend_dir(),
        config_path=Path(config_path) if config_path else default_config_path(),
        api_schema=True,
    )
