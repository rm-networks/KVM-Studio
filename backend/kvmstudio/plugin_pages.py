"""The pages of the plugins (F-134): what the windows they add show.

A page is free to hold what it wants, scripts and addresses of the Internet
included. In exchange it is kept apart: the browser gives it an origin of its
own (sandbox), so that it reaches neither the interface nor its token. It talks
to the code of its plugin through the interface, with kvmstudio.js.
"""

from __future__ import annotations

import mimetypes
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, PlainTextResponse, Response

from .security_headers import PLUGIN_PAGES
from .services.plugins import Plugins

SCRIPT = Path(__file__).with_name("plugin_page.js")
# The registry of Windows can call a script plain text, which no browser runs.
TYPES = {
    ".html": "text/html",
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".css": "text/css",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".wasm": "application/wasm",
}

router = APIRouter(prefix=PLUGIN_PAGES.rstrip("/"), include_in_schema=False)


@router.get("/{key}/{name:path}")
def page(request: Request, key: str, name: str) -> Response:
    """key: given to the interface when it opened the window."""
    plugins: Plugins = request.app.state.plugins
    file = SCRIPT if name == "kvmstudio.js" else plugins.page_file(key, name)
    if file is None:
        return PlainTextResponse("Not found", status_code=404)
    kind = TYPES.get(file.suffix.lower()) or mimetypes.guess_type(file.name)[0]
    # Its origin is its own: modules, fonts and fetch() need to be allowed here.
    headers = {"Access-Control-Allow-Origin": "*", "Cache-Control": "no-store"}
    return FileResponse(file, media_type=kind or "application/octet-stream", headers=headers)
