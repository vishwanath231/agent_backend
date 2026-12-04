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


class SendDeferred(AppError):
    """Raised by the execution service when an external send falls outside the configured send window (P-01 §11).
    Not a ToolError on purpose: callers' send-failure handling must not treat it as a failure. The task runtime
    reschedules the task for `not_before`; the follow-up send endpoints queue a resend task."""

    status, code = 202, "SEND_DEFERRED"

    def __init__(self, detail: str, *, not_before: Any, execution_key: str, approval_id: str | None):
        super().__init__(detail, extra={"not_before": not_before.isoformat(), "approval_id": approval_id,
                                        "execution_key": execution_key})
        self.not_before = not_before
        self.execution_key = execution_key
        self.approval_id = approval_id
