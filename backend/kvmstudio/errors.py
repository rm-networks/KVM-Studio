"""Errors of the HTTP API: a stable code the frontend translates, and a message."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .backend.errors import (
    BackendError,
    Conflict,
    Denied,
    Failed,
    Invalid,
    Malformed,
    NotFound,
    Rejected,
    TimedOut,
    Unavailable,
    Unsupported,
    from_native,
)

log = logging.getLogger(__name__)


class ErrorBody(BaseModel):
    code: str
    detail: str


class ApiError(BaseModel):
    error: ErrorBody


# The HTTP status of each kind of failure a backend reports.
_STATUS: dict[type[BackendError], int] = {
    Invalid: 422,
    NotFound: 404,
    Conflict: 409,
    Denied: 403,
    Unsupported: 501,
    Unavailable: 503,
    Malformed: 502,
    Rejected: 400,
    TimedOut: 504,
    Failed: 500,
}


class ApiException(BackendError):
    """An error of the core, with its HTTP status given.

    It is a BackendError, so a backend may let one through unchanged, and code
    catching the failures of a backend catches it too.
    """

    def __init__(self, status: int, code: str, detail: str) -> None:
        super().__init__(code, detail)
        self.status = status


def status_of(error: BackendError) -> int:
    if isinstance(error, ApiException):
        return error.status
    for kind in type(error).__mro__:
        if kind in _STATUS:
            return _STATUS[kind]
    return 500


def classify(exc: BaseException) -> tuple[int, str]:
    """HTTP status and code of a failure reported by the backend."""
    error = from_native(exc)
    if error is None:
        return 500, "internal.error"
    return status_of(error), error.code


def error_response(status: int, code: str, detail: str) -> JSONResponse:
    body = ApiError(error=ErrorBody(code=code, detail=detail))
    return JSONResponse(status_code=status, content=body.model_dump())


async def backend_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    error = from_native(exc)
    if error is None:
        raise exc
    return error_response(status_of(error), error.code, error.detail)


async def internal_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """What nobody expected: written in full to the log, named in the answer."""
    log.error("%s %s", request.method, request.url.path, exc_info=exc)
    # A sharing account learns nothing of this computer from it.
    owner = getattr(request.state, "role", "") == "owner"
    said = f"{type(exc).__name__}: {exc}" if owner else type(exc).__name__
    return error_response(500, "internal.error", said)


async def api_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, ApiException):
        raise exc
    return error_response(exc.status, exc.code, exc.detail)


async def validation_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    errors: list[dict[str, Any]] = getattr(exc, "errors", list)()
    detail = "; ".join(
        f"{'.'.join(str(p) for p in e.get('loc', ())[1:])}: {e.get('msg', '')}" for e in errors
    )
    return error_response(422, "request.invalid", detail or "invalid request")
