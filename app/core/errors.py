"""RFC 7807 problem+json errors with stable codes."""
from __future__ import annotations

from typing import Any


class AppError(Exception):
    status = 400
    code = "BAD_REQUEST"

    def __init__(self, detail: str, *, code: str | None = None, status: int | None = None, extra: dict[str, Any] | None = None):
        super().__init__(detail)
        self.detail = detail
        if code:
            self.code = code
        if status:
            self.status = status
        self.extra = extra or {}


class NotFound(AppError):
    status, code = 404, "NOT_FOUND"


class Forbidden(AppError):
    status, code = 403, "FORBIDDEN"


class Unauthorized(AppError):
    status, code = 401, "UNAUTHENTICATED"


class Conflict(AppError):
    status, code = 409, "CONFLICT"


class PreconditionFailed(AppError):
    status, code = 412, "VERSION_CONFLICT"


class Invalid(AppError):
    status, code = 422, "VALIDATION_FAILED"


class ToolError(AppError):
    """Raised by tools; code is one of the Ch 15 error codes."""

    status = 502
