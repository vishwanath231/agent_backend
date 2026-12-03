"""Runtime skills administration (registry view, enable/disable, execution traces).

Read: agents.read. Enable/disable: agents.control (audited). Guardrail and rules skills cannot be disabled.
Skill files are served read-only and only when declared in the skill's front matter.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import require, rows
from app.core.errors import Invalid, NotFound
from app.db import get_db
from app.models.platform import SkillControl, SkillExecution, User
from app.platform import skills

router = APIRouter(prefix="/api/v1/skills", tags=["skills"])


def _summary(db: Session, s: skills.Skill) -> dict:
    m = s.meta
    ctl = db.get(SkillControl, s.id)
    n, last_at = db.execute(select(func.count(SkillExecution.id), func.max(SkillExecution.created_at))
                            .where(SkillExecution.skill_id == s.id)).one()
    errors = db.execute(select(func.count(SkillExecution.id)).where(SkillExecution.skill_id == s.id,
                                                                    SkillExecution.status == "error")).scalar()
    return {"id": s.id, "name": m.name, "version": m.version, "kind": m.kind, "description": m.description, "agents": m.agents,
            "requirement_ids": m.requirement_ids, "owner": m.owner, "required": m.required,
            "capabilities": sorted({b.capability for b in m.bindings}), "purposes": [b.purpose for b in m.bindings if b.purpose],
            "always_include_for": m.always_include_for, "includes": m.includes, "allowed_tools": m.allowed_tools,
            "model_tier": m.model_tier, "approval_actions": m.approval_actions,
            "enabled": ctl is None or ctl.enabled, "disabled_reason": ctl.reason if ctl and not ctl.enabled else None,
            "executions": n, "errors": errors, "last_execution_at": last_at.isoformat() if last_at else None,
            "has_eval": m.eval is not None}


@router.get("")
def list_skills(user: User = Depends(require("agents.read")), db: Session = Depends(get_db)):
    reg = skills.registry()
    return {"runtime_version": skills.SKILL_RUNTIME_VERSION, "discovery_errors": reg.errors,
            "skills": [_summary(db, s) for s in sorted(reg.skills.values(), key=lambda x: x.id)]}


@router.get("/executions")
def list_executions(skill_id: str | None = None, agent_id: str | None = None, trace_id: str | None = None,
                    status: str | None = None, limit: int = 100, user: User = Depends(require("agents.read")),
                    db: Session = Depends(get_db)):
    q = select(SkillExecution).order_by(SkillExecution.id.desc()).limit(max(1, min(limit, 500)))
    for col, val in ((SkillExecution.skill_id, skill_id), (SkillExecution.agent_id, agent_id),
                     (SkillExecution.trace_id, trace_id), (SkillExecution.status, status)):
        if val:
            q = q.where(col == val)
    return {"items": rows(db.execute(q).scalars())}


@router.get("/{skill_id}")
def get_skill(skill_id: str, user: User = Depends(require("agents.read")), db: Session = Depends(get_db)):
    s = skills.registry().get(skill_id)
    m = s.meta
    files = [*m.templates, *m.references, *(x for x in (m.output_schema, m.prompt_examples) if x),
             *([m.eval.dataset] if m.eval else [])]
    recent = db.execute(select(SkillExecution).where(SkillExecution.skill_id == s.id).order_by(SkillExecution.id.desc()).limit(25)).scalars()
    return {**_summary(db, s), "content_hash": s.content_hash(), "sections": s.sections(), "files": files,
            "recent_executions": rows(recent)}


@router.get("/{skill_id}/files/{path:path}")
def get_skill_file(skill_id: str, path: str, user: User = Depends(require("agents.read"))):
    s = skills.registry().get(skill_id)
    m = s.meta
    declared = {*m.templates, *m.references, *(x for x in (m.output_schema, m.prompt_examples) if x), *([m.eval.dataset] if m.eval else [])}
    if path not in declared:
        raise NotFound("file is not declared by this skill")
    return {"path": path, "content": s._read(path)}


class ToggleIn(BaseModel):
    reason: str | None = Field(None, max_length=500)


@router.post("/{skill_id}/disable")
def disable(skill_id: str, body: ToggleIn, user: User = Depends(require("agents.control")), db: Session = Depends(get_db)):
    if not (body.reason or "").strip():
        raise Invalid("a reason is required to disable a skill", code="REASON_REQUIRED")
    skills.set_enabled(db, skill_id, False, user.id, body.reason)
    db.commit()
    return {"skill_id": skill_id, "enabled": False}


@router.post("/{skill_id}/enable")
def enable(skill_id: str, body: ToggleIn, user: User = Depends(require("agents.control")), db: Session = Depends(get_db)):
    skills.set_enabled(db, skill_id, True, user.id, body.reason)
    db.commit()
    return {"skill_id": skill_id, "enabled": True}
