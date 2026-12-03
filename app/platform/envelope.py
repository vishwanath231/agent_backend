"""P-02 common result envelope. Every capability returns one; validated before it is stored."""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

Status = Literal[
    "completed", "completed_with_gaps", "needs_info", "waiting_peer", "waiting_approval",
    "blocked", "failed", "rejected",
]

LOW_CONFIDENCE = Decimal("0.7")


class Source(BaseModel):
    kind: str  # mail|attachment|erp|crm|peer|policy|calculation|user
    ref: str
    locator: str | None = None  # e.g. "Quote!B7", "page 1", "line 4"
    as_of: str | None = None
    data_mode: Literal["live", "simulated"] = "live"


class Conflict(BaseModel):
    field: str
    values: list[Any]
    note: str | None = None


class NextAction(BaseModel):
    action: str
    owner: str | None = None
    detail: str | None = None


class EnvelopeError(BaseModel):
    code: str
    message: str
    retryable: bool = False


class Envelope(BaseModel):
    task_id: str | None = None
    agent_id: str
    capability: str
    status: Status
    summary: str
    data: dict[str, Any] = Field(default_factory=dict)
    missing_fields: list[str] = Field(default_factory=list)
    conflicts: list[Conflict] = Field(default_factory=list)
    confidence: Decimal | None = None
    sources: list[Source] = Field(default_factory=list)
    next_actions: list[NextAction] = Field(default_factory=list)
    error: EnvelopeError | None = None
    data_mode: Literal["live", "simulated"] = "live"
    as_of: str | None = None

    @field_validator("confidence")
    @classmethod
    def _conf_range(cls, v):
        if v is not None and not (Decimal(0) <= v <= Decimal(1)):
            raise ValueError("confidence must be in [0,1]")
        return v

    @model_validator(mode="after")
    def _rules(self):
        # Never-invent: a "completed" result may not carry gaps; low confidence becomes a gap.
        if self.status == "completed" and (self.missing_fields or self.conflicts):
            self.status = "completed_with_gaps"
        if self.status == "completed" and self.confidence is not None and self.confidence < LOW_CONFIDENCE:
            self.status = "completed_with_gaps"
            self.next_actions.append(NextAction(action="human_review", detail="confidence below 0.7"))
        if self.status == "failed" and self.error is None:
            raise ValueError("failed envelope requires error")
        return self

    def dump(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


def ok(agent_id: str, capability: str, summary: str, data: dict | None = None, **kw) -> Envelope:
    return Envelope(agent_id=agent_id, capability=capability, status=kw.pop("status", "completed"),
                    summary=summary, data=data or {}, **kw)


def fail(agent_id: str, capability: str, code: str, message: str, retryable: bool = False, **kw) -> Envelope:
    return Envelope(agent_id=agent_id, capability=capability, status="failed", summary=message,
                    error=EnvelopeError(code=code, message=message, retryable=retryable), **kw)
