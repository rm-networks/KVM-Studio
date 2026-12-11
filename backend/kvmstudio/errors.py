"""Errors of the HTTP API: a stable code the frontend translates, and a message."""

from __future__ import annotations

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
    Unavailable,
    Unsupported,
    from_native,
)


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
    Failed: 500,
}


def status_of(error: BackendError) -> int:
    for kind in type(error).__mro__:
        if kind in _STATUS:
            return _STATUS[kind]
    return 500


class ApiException(Exception):
    def __init__(self, status: int, code: str, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail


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
