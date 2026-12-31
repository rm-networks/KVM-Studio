"""The tray icon's view of running VMs, through the backend API.

The tray runs in the main process, without libvirt: it asks the backend, with
the session token, which VMs run and what to do with them before quitting or
switching to window mode.
"""

from __future__ import annotations

import json
import urllib.request
from typing import Any
from urllib.parse import urlsplit

TIMEOUT = 15.0
# The memory of the VMs is written to a disk that may be slow.
ACT_TIMEOUT = 3600.0


class SessionClient:
    def __init__(self, url: str) -> None:
        parts = urlsplit(url)
        self._base = f"{parts.scheme}://{parts.netloc}/api"
        self._token = parts.fragment.removeprefix("token=")

    def _call(self, method: str, path: str, body: Any = None, timeout: float = TIMEOUT) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(  # noqa: S310 (our own 127.0.0.1 URL)
            self._base + path,
            data=data,
            method=method,
            headers={"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=timeout) as answer:  # noqa: S310
            raw = answer.read()
        return json.loads(raw) if raw else None

    def running(self) -> list[str]:
        return [vm["name"] for vm in self._call("GET", "/session/running")]

    def workspace(self) -> dict[str, Any]:
        config = self._call("GET", "/preferences")["config"]
        return dict(config.get("workspace", {}))

    def can_suspend(self) -> bool:
        return bool(self._call("GET", "/info")["features"]["suspend"])

    def link(self, purpose: str = "open") -> str:
        """The page's address with a fresh single-use code (without, if the backend is silent).

        A browser is started with this link on its command line, which other
        accounts can read: it never carries the token.
        """
        page = self._base.removesuffix("/api") + "/"
        try:
            code = self._call("POST", "/auth/link", {"purpose": purpose})["code"]
        except (OSError, ValueError, KeyError, TypeError):
            return page
        return f"{page}#code={code}"

    def hide_reminder(self) -> None:
        config = self._call("GET", "/preferences")["config"]
        config.setdefault("workspace", {})["close_reminder"] = False
        self._call("PUT", "/preferences", config)

    def act(self, action: str) -> list[tuple[str, str, str]]:
        """suspend, shutdown or poweroff every running VM.

        Returns those that failed: name, code and what the hypervisor said.
        """
        result = self._call("POST", f"/session/running/{action}", timeout=ACT_TIMEOUT)
        return [(f["name"], f["code"], f["detail"]) for f in result["failed"]]
