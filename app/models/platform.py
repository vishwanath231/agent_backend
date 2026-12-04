"""Platform tables: identity, tasks, workflows, events, approvals, executions, artifacts, audit."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.timeutil import now
from app.db import Base
from app.models.common import Audited


class User(Base, Audited):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # e.g. USR-SH-01
    email: Mapped[str] = mapped_column(String(200), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    roles: Mapped[list] = mapped_column(default=list)
    password_hash: Mapped[str] = mapped_column(String(300))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delegate_to: Mapped[str | None] = mapped_column(String(32))
    delegate_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserSession(Base):
    __tablename__ = "user_sessions"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)  # sha256 of token
    user_id: Mapped[str] = mapped_column(ForeignKey("identity.users.id"), index=True)
    csrf_token: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ip: Mapped[str | None] = mapped_column(String(64))
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class Sequence(Base):
    __tablename__ = "sequences"
    prefix: Mapped[str] = mapped_column(String(10), primary_key=True)
    year: Mapped[int] = mapped_column(Integer, primary_key=True)
    value: Mapped[int] = mapped_column(Integer, default=0)


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_keys"
    key: Mapped[str] = mapped_column(String(200), primary_key=True)  # user|route|key
    request_hash: Mapped[str] = mapped_column(String(64))
    status_code: Mapped[int] = mapped_column(Integer)
    response: Mapped[dict] = mapped_column(default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Policy(Base, Audited):
    """The policy value in force (implementation doc §16.3.33: "policy_value versioned, effective_from"). Every change is
    first written as an append-only PolicyVersion; this row only mirrors the version that is currently effective."""

    __tablename__ = "policies"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[dict] = mapped_column(default=dict)
    description: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))  # effective version number
    effective_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (CheckConstraint("version >= 1", name="version_positive"),)


class PolicyVersion(Base):
    """S-5 / JR-SEC-05 "Policy edits versioned and audited": one immutable row per policy version, with who changed it,
    why, the recorded sponsor sign-off (UI-PL-06, P-08 §10) and from when it applies. Append-only (trigger + grants):
    a scheduled version that should not apply is replaced by a newer version, never edited."""

    __tablename__ = "policy_versions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(80), index=True)
    version: Mapped[int] = mapped_column(Integer)
    value: Mapped[dict] = mapped_column()
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str] = mapped_column(Text)
    sign_off_ref: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    created_by: Mapped[str] = mapped_column(String(64))
    __table_args__ = (
        UniqueConstraint("key", "version", name="uq_policy_versions_key_version"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("length(trim(reason)) > 0", name="reason_present"),
        {"comment": "Append-only policy history (S-5, JR-SEC-05). UPDATE/DELETE rejected by trigger; runtime role has "
                    "SELECT, INSERT only."},
    )


class AgentControl(Base, Audited):
    """Pause/resume per agent or capability; '*' row = emergency stop."""

    __tablename__ = "agent_controls"
    scope: Mapped[str] = mapped_column(String(80), primary_key=True)  # '*', 'AG-02', 'AG-04:PRC.SEND_PO'
    paused: Mapped[bool] = mapped_column(Boolean, default=False)
    reason: Mapped[str | None] = mapped_column(Text)


class Workflow(Base, Audited):
    __tablename__ = "workflows"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    definition: Mapped[str] = mapped_column(String(20))  # WF-01, WF-02, WF-04, XWF-01
    status: Mapped[str] = mapped_column(String(30), default="running")  # running|waiting|completed|completed_with_gaps|failed|cancelled
    current_step: Mapped[str | None] = mapped_column(String(60))
    state: Mapped[dict] = mapped_column(default=dict)
    steps: Mapped[list] = mapped_column(default=list)  # step log
    trace_id: Mapped[str] = mapped_column(String(40))
    parent_workflow_id: Mapped[str | None] = mapped_column(String(40))
    entity_type: Mapped[str | None] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(40))
    wait_kind: Mapped[str | None] = mapped_column(String(20))  # task|approval|event|human
    wait_key: Mapped[str | None] = mapped_column(String(200))
    wake_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # SLA (Stage 2, P-07 §2 "workflow ... sla_due_at", WF-01 §2.4): deadline of the open segment (quote pack), NULL
    # while paused on customer-owned missing fields or once met; segment details live in state["sla"].
    sla_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sla_breached_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_workflows_sla_open", "sla_due_at", postgresql_where=text("sla_due_at IS NOT NULL AND sla_breached_at IS NULL")),
    )


class Task(Base, Audited):
    __tablename__ = "tasks"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    agent_id: Mapped[str] = mapped_column(String(10))
    capability: Mapped[str] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(30), default="created")
    priority: Mapped[int] = mapped_column(Integer, default=40)
    input: Mapped[dict] = mapped_column(default=dict)
    result: Mapped[dict | None] = mapped_column()
    error: Mapped[dict | None] = mapped_column()
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    not_before: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_owner: Mapped[str | None] = mapped_column(String(80))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    timeout_s: Mapped[int] = mapped_column(Integer, default=120)
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    idempotency_key: Mapped[str | None] = mapped_column(String(200), unique=True)
    workflow_id: Mapped[str | None] = mapped_column(String(40), index=True)
    workflow_step: Mapped[str | None] = mapped_column(String(60))
    parent_task_id: Mapped[str | None] = mapped_column(String(40))
    requested_by: Mapped[str | None] = mapped_column(String(40))
    trace_id: Mapped[str | None] = mapped_column(String(40), index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # SLA (Stage 2, P-01 §5.1 "sla_due_at  Deadline", P-02 §5 "Notify owner when sla_due_at is missed"). Set only for
    # capabilities with a documented SLA (policy `sla`); sla_breached_at is stamped once by JOB-05 (idempotent).
    sla_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sla_breached_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_tasks_queue", "status", "priority", "not_before"),
        Index("ix_tasks_sla_open", "sla_due_at", postgresql_where=text("sla_due_at IS NOT NULL AND sla_breached_at IS NULL")),
        Index("ix_tasks_lease", "lease_expires_at", postgresql_where=text("status = 'in_progress'")),  # JOB-12 recovery
        # P-01 §5 / P-02 §3.1 task states (+ retry_wait for back-off, rejected for envelopes rejected by the agent)
        CheckConstraint("status IN ('created', 'assigned', 'in_progress', 'retry_wait', 'blocked', 'waiting_peer', "
                        "'waiting_approval', 'completed', 'completed_with_gaps', 'failed', 'rejected', 'cancelled')",
                        name="status"),
        CheckConstraint("attempts >= 0 AND max_attempts >= 1", name="attempts"),
    )


class AgentRun(Base):
    """One LLM call (cost, tokens, prompt hash, provider) - Ch 18."""

    __tablename__ = "agent_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str | None] = mapped_column(String(40), index=True)
    agent_id: Mapped[str | None] = mapped_column(String(10))
    purpose: Mapped[str] = mapped_column(String(60))
    provider: Mapped[str] = mapped_column(String(30))
    model: Mapped[str] = mapped_column(String(60))
    prompt_hash: Mapped[str] = mapped_column(String(64))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_inr: Mapped[Decimal] = mapped_column(default=Decimal("0"))
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="ok")
    error: Mapped[str | None] = mapped_column(Text)
    trace_id: Mapped[str | None] = mapped_column(String(40))
    skills: Mapped[list | None] = mapped_column(default=None)  # ["SKL-SA-02@1.0.0", ...] prompt version (P-02 §15)
    # LLM gateway (docs/architecture/llm-gateway.md): routing + attribution. `model` is the model that ANSWERED
    # (from the gateway), `model_alias` what the routing policy asked for.
    model_alias: Mapped[str | None] = mapped_column(String(40))
    skill_id: Mapped[str | None] = mapped_column(String(12), index=True)
    correlation_id: Mapped[str | None] = mapped_column(String(60))
    gateway_call_id: Mapped[str | None] = mapped_column(String(64))
    route: Mapped[str | None] = mapped_column(String(20))  # primary | fallback | escalation
    routed_from: Mapped[str | None] = mapped_column(String(40))  # alias that failed / was escalated from
    retries: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    error_category: Mapped[str | None] = mapped_column(String(40))
    # MA-1: the model step's id, sent as the gateway tag `step:<id>` on every call of the step (tool rounds, retries),
    # so each billed gateway call joins this row exactly. NULL for rows written before MA-1.
    step_id: Mapped[str | None] = mapped_column(String(36), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    __table_args__ = (
        Index("ix_agent_runs_created_at", "created_at"),  # budget sum + usage windows
        CheckConstraint("route IS NULL OR route IN ('primary', 'fallback', 'escalation')", name="route"),
        CheckConstraint("retries >= 0", name="retries"),
    )


class SkillExecution(Base):
    """One execution of a runtime skill inside a capability (trace: agent, skill, version, model, tools, tokens)."""

    __tablename__ = "skill_executions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    skill_id: Mapped[str] = mapped_column(String(12), index=True)
    skill_name: Mapped[str] = mapped_column(String(60))
    skill_version: Mapped[str] = mapped_column(String(20))
    skill_hash: Mapped[str] = mapped_column(String(64))
    included: Mapped[list] = mapped_column(default=list)  # rules/guardrail skills composed into the same prompt
    agent_id: Mapped[str] = mapped_column(String(10), index=True)
    capability: Mapped[str | None] = mapped_column(String(60))
    purpose: Mapped[str | None] = mapped_column(String(60))
    task_id: Mapped[str | None] = mapped_column(String(40), index=True)
    workflow_id: Mapped[str | None] = mapped_column(String(40))
    trace_id: Mapped[str | None] = mapped_column(String(40), index=True)
    provider: Mapped[str | None] = mapped_column(String(30))
    model: Mapped[str | None] = mapped_column(String(60))
    llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    tools_invoked: Mapped[list] = mapped_column(default=list)
    tools_denied: Mapped[list] = mapped_column(default=list)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="ok")  # ok | error
    error_code: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class SkillControl(Base, Audited):
    """Admin enable/disable per runtime skill (guardrail and rules skills cannot be disabled)."""

    __tablename__ = "skill_controls"
    skill_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    reason: Mapped[str | None] = mapped_column(Text)


class ToolCall(Base):
    __tablename__ = "tool_calls"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str | None] = mapped_column(String(40), index=True)
    agent_id: Mapped[str | None] = mapped_column(String(10))
    tool_id: Mapped[str] = mapped_column(String(20))
    tool_name: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(20))
    error_code: Mapped[str | None] = mapped_column(String(40))
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    input_digest: Mapped[str | None] = mapped_column(String(64))
    trace_id: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Event(Base):
    """Transactional outbox + event log. dedupe_key unique prevents duplicate events."""

    __tablename__ = "events"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(60), index=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    producer: Mapped[str] = mapped_column(String(20))
    workflow_id: Mapped[str | None] = mapped_column(String(40))
    trace_id: Mapped[str | None] = mapped_column(String(40))
    severity: Mapped[str] = mapped_column(String(10), default="info")
    dedupe_key: Mapped[str] = mapped_column(String(250), unique=True)
    entity_type: Mapped[str | None] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(40))
    entity_version: Mapped[int | None] = mapped_column(Integer)
    data_mode: Mapped[str] = mapped_column(String(10), default="live")
    data: Mapped[dict] = mapped_column(default=dict)
    dispatched: Mapped[bool] = mapped_column(Boolean, default=False)
    dispatch_attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dead_letter: Mapped[bool] = mapped_column(Boolean, default=False)
    last_error: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        # outbox scan (16.3.29 "delivered_at IS NULL"): only undelivered, live events are indexed
        Index("ix_events_pending", "occurred_at", postgresql_where=text("dispatched = false AND dead_letter = false")),
        Index(None, "entity_type", "entity_id"),
    )


class ArtifactSnapshot(Base):
    """Immutable copy of exactly what an approver was shown (P-04 §5, 16.3.8 "platform keeps versions and approvals").

    Written when an approval is requested: the canonical payload whose SHA-256 is the approval's artifact_hash. Editing
    the live quotation/PO afterwards cannot change it (no UPDATE path in code; content_hash re-verified on write), so
    every approved or sent version stays reconstructable even though the working record is revised in place."""

    __tablename__ = "artifact_snapshots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    artifact_type: Mapped[str] = mapped_column(String(40))  # quotation|rfq|comparison|purchase_order
    artifact_id: Mapped[str] = mapped_column(String(40))
    artifact_version: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    created_by: Mapped[str] = mapped_column(String(64))
    trace_id: Mapped[str | None] = mapped_column(String(40))
    __table_args__ = (
        UniqueConstraint("artifact_type", "artifact_id", "content_hash"),
        Index(None, "artifact_type", "artifact_id", "artifact_version"),
        CheckConstraint("length(content_hash) = 64", name="hash_length"),
        CheckConstraint("artifact_version >= 1", name="version_positive"),
        {"comment": "Immutable copy of the exact artifact content an approval was requested for "
                    "(content_hash = approvals.artifact_hash)."},
    )


class Approval(Base, Audited):
    __tablename__ = "approvals"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    action: Mapped[str] = mapped_column(String(30))  # AP-QUO-SEND ...
    status: Mapped[str] = mapped_column(String(30), default="pending")
    band: Mapped[str | None] = mapped_column(String(4))
    amount: Mapped[Decimal | None] = mapped_column()
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    artifact_type: Mapped[str] = mapped_column(String(40))
    artifact_id: Mapped[str] = mapped_column(String(40), index=True)
    artifact_version: Mapped[int] = mapped_column(Integer, default=1)
    artifact_hash: Mapped[str] = mapped_column(String(64))
    package: Mapped[dict] = mapped_column(default=dict)  # P-04 §4 ten sections
    required_roles: Mapped[list] = mapped_column(default=list)  # sequential stages e.g. [["purchase_manager"],["finance"]]
    stage: Mapped[int] = mapped_column(Integer, default=0)
    requested_by: Mapped[str] = mapped_column(String(40))  # agent id or user id
    requested_for_user: Mapped[str | None] = mapped_column(String(40))  # human owner of the request
    decisions: Mapped[list] = mapped_column(default=list)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    execution_status: Mapped[str | None] = mapped_column(String(30))
    workflow_id: Mapped[str | None] = mapped_column(String(40))
    related: Mapped[dict] = mapped_column(default=dict)
    trace_id: Mapped[str | None] = mapped_column(String(40), index=True)
    snapshot_id: Mapped[int | None] = mapped_column(ForeignKey("governance.artifact_snapshots.id"), index=True)
    # S-5: the policy versions the requirement (band, roles, expiry) was derived from, e.g. {"approval_matrix": 3}.
    # A policy change re-derives the requirement of pending approvals; nothing is approved under a version it was not
    # checked against.
    policy_versions: Mapped[dict] = mapped_column(default=dict, server_default=text("'{}'::jsonb"))
    # SLA (Stage 2, WF-01 §2.4 "Approval 4 business hours", P-05 §6 "SLA clock visible. Escalation banner if overdue").
    sla_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sla_breached_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        Index(None, "status", "action"),  # approval queue
        Index("ix_approvals_sla_open", "sla_due_at", postgresql_where=text("status = 'pending' AND sla_due_at IS NOT NULL AND sla_breached_at IS NULL")),
        CheckConstraint("status IN ('pending', 'approved', 'rejected', 'changes_requested', 'expired', 'cancelled')",
                        name="status"),  # 16.3.26
        CheckConstraint("action IN ('AP-QUO-SEND', 'AP-DISC', 'AP-DEL-COMMIT', 'AP-RFQ-SEND', 'AP-SUP-SELECT', "
                        "'AP-PO-ISSUE', 'AP-FUP-SEND', 'AP-SUP-FUP-SEND')", name="action"),  # 16.5 (+ follow-up sends, S-2/S-3)
        CheckConstraint("amount IS NULL OR amount >= 0", name="amount_non_negative"),
        CheckConstraint("length(artifact_hash) = 64", name="hash_length"),
        CheckConstraint("band IS NULL OR band IN ('B1', 'B2', 'B3')", name="band"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_iso"),
    )


class Execution(Base, Audited):
    __tablename__ = "executions"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    execution_key: Mapped[str] = mapped_column(String(250), unique=True)
    action_type: Mapped[str] = mapped_column(String(40))
    approval_id: Mapped[str | None] = mapped_column(ForeignKey("governance.approvals.id"), index=True)
    artifact_id: Mapped[str] = mapped_column(String(40))
    artifact_version: Mapped[int] = mapped_column(Integer)
    recipient: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|sent|failed|blocked
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    provider_message_id: Mapped[str | None] = mapped_column(String(200))
    target_mode: Mapped[str] = mapped_column(String(20), default="simulator")
    error: Mapped[str | None] = mapped_column(Text)
    trace_id: Mapped[str | None] = mapped_column(String(40))
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'sent', 'failed', 'blocked')", name="status"),
        CheckConstraint("attempts >= 0", name="attempts"),
    )


class Artifact(Base, Audited):
    __tablename__ = "artifacts"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    kind: Mapped[str] = mapped_column(String(40))  # quotation_pdf, rfq_pdf, po_pdf, attachment
    filename: Mapped[str] = mapped_column(String(250))
    content_type: Mapped[str] = mapped_column(String(100))
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)
    storage_path: Mapped[str] = mapped_column(String(400))
    entity_type: Mapped[str | None] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(40), index=True)
    party_id: Mapped[str | None] = mapped_column(String(40))
    classification: Mapped[str] = mapped_column(String(20), default="internal")
    __table_args__ = (
        Index(None, "sha256"),  # 16.3.31
        CheckConstraint("size >= 0", name="size_non_negative"),
        CheckConstraint("length(sha256) = 64", name="sha256_length"),
    )


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str | None] = mapped_column(String(40), index=True)
    role: Mapped[str | None] = mapped_column(String(40), index=True)
    kind: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str | None] = mapped_column(Text)
    link: Mapped[str | None] = mapped_column(String(300))
    dedupe_key: Mapped[str | None] = mapped_column(String(250), unique=True)
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (Index("ix_notifications_unread", "role", "user_id", postgresql_where=text("read = false")),)


class AuditLog(Base):
    """Append-only, hash-chained (prev_hash -> hash) for tamper evidence."""

    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    actor: Mapped[str] = mapped_column(String(40))
    actor_type: Mapped[str] = mapped_column(String(10))  # user|agent|system
    action: Mapped[str] = mapped_column(String(80))
    entity_type: Mapped[str | None] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(40), index=True)
    details: Mapped[dict] = mapped_column(default=dict)
    trace_id: Mapped[str | None] = mapped_column(String(40), index=True)
    ip: Mapped[str | None] = mapped_column(String(64))
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))
    __table_args__ = (
        Index(None, "entity_type", "entity_id"),  # 16.3.32
        Index(None, "ts"),
        CheckConstraint("actor_type IN ('user', 'agent', 'system')", name="actor_type"),
        {"comment": "Append-only, hash-chained (prev_hash -> hash). UPDATE/DELETE rejected by trigger; runtime role has "
                    "SELECT, INSERT only."},
    )


class JobLock(Base):
    __tablename__ = "job_locks"
    job_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    locked_by: Mapped[str | None] = mapped_column(String(80))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str | None] = mapped_column(String(20))
    last_detail: Mapped[str | None] = mapped_column(Text)


class MailConnection(Base, Audited):
    """A connected external mailbox (PROPOSED, B-04). One row per provider. Tokens are Fernet-encrypted with a key
    derived from the provider client secret; the access token is never stored. The OAuth state is single use."""
    __tablename__ = "mail_connections"
    __table_args__ = (CheckConstraint("status IN ('pending', 'connected', 'error', 'disconnected')", name="status"),)
    provider: Mapped[str] = mapped_column(String(20), primary_key=True)  # outlook
    status: Mapped[str] = mapped_column(String(20), default="disconnected")
    account_email: Mapped[str | None] = mapped_column(String(200))
    refresh_token_enc: Mapped[str | None] = mapped_column(Text)
    folder_id: Mapped[str | None] = mapped_column(String(300))
    delta_link: Mapped[str | None] = mapped_column(Text)
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    connected_by: Mapped[str | None] = mapped_column(String(32))
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    oauth_state_hash: Mapped[str | None] = mapped_column(String(64))
    oauth_verifier_enc: Mapped[str | None] = mapped_column(Text)
    oauth_user_id: Mapped[str | None] = mapped_column(String(32))
    oauth_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MailMessage(Base, Audited):
    __tablename__ = "mail_messages"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    provider_message_id: Mapped[str] = mapped_column(String(250), unique=True)
    mailbox: Mapped[str] = mapped_column(String(20))  # sales|purchase
    direction: Mapped[str] = mapped_column(String(10))  # in|out
    thread_id: Mapped[str | None] = mapped_column(ForeignKey("integration.conversation_threads.id"), index=True)
    in_reply_to: Mapped[str | None] = mapped_column(String(250))
    from_addr: Mapped[str] = mapped_column(String(250))
    to_addrs: Mapped[list] = mapped_column(default=list)
    cc_addrs: Mapped[list] = mapped_column(default=list)
    subject: Mapped[str] = mapped_column(String(500))
    body_text: Mapped[str] = mapped_column(Text)
    attachment_ids: Mapped[list] = mapped_column(default=list)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    classification: Mapped[str | None] = mapped_column(String(30))
    classification_confidence: Mapped[Decimal | None] = mapped_column()
    party_type: Mapped[str | None] = mapped_column(String(10))
    party_id: Mapped[str | None] = mapped_column(String(40), index=True)
    linked_entity_type: Mapped[str | None] = mapped_column(String(40))
    linked_entity_id: Mapped[str | None] = mapped_column(String(40))
    source: Mapped[str] = mapped_column(String(20), default="simulator")  # simulator|eml|gmail|smtp
    processed: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (
        Index(None, "received_at"),  # 16.3.3
        CheckConstraint("direction IN ('in', 'out')", name="direction"),
        CheckConstraint("mailbox IN ('sales', 'purchase')", name="mailbox"),
    )


class ConversationThread(Base, Audited):
    __tablename__ = "conversation_threads"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    mailbox: Mapped[str] = mapped_column(String(20))
    subject: Mapped[str] = mapped_column(String(500))
    party_type: Mapped[str | None] = mapped_column(String(10))
    party_id: Mapped[str | None] = mapped_column(String(40), index=True)
    root_message_id: Mapped[str | None] = mapped_column(String(250))
    last_message_id: Mapped[str | None] = mapped_column(String(250))
    entity_type: Mapped[str | None] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(40))

    __table_args__ = (UniqueConstraint("mailbox", "root_message_id", name="uq_thread_root"),)
