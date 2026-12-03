"""Runtime business skills (Ch 6.8, 11.10, 15.2): registry, discovery, validation, selection, progressive
loading, prompt composition, execution scope (tool allowlist + tracing) and admin enable/disable.

A skill is a versioned, provider-independent folder ``skills/<name>/SKILL.md`` (YAML front matter +
markdown sections) with optional ``references/``, ``templates/``, ``schemas/`` and ``examples/``.
Skills are *content*, never code: they cannot approve, send, compute prices or grant permissions.

Security model (the application enforces everything; a skill only narrows):
* A skill may list ``allowed_tools``; inside its execution scope ``tools.call`` refuses any other tool.
  The agent allowlist and the EXEC (execution-service only) rule in ``tools.call`` still apply, so a
  skill can never widen access. Validation refuses skills that list EXEC tools or tools of other agents.
* Guardrail and rules skills (``required: true``) cannot be disabled.
* Progressive loading: only front matter is parsed at start-up; bodies, references and templates are read
  on first use, cached by file mtime, size-capped, and only the prompt sections are sent to a model.
"""
from __future__ import annotations

import contextvars
import hashlib
import json
import logging
import re
import string
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, TypeVar

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ToolError
from app.core.logging import trace_id_var

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

SKILL_RUNTIME_VERSION = "1.0"
REQUIRED_SECTIONS = ["Objective", "Triggers", "Preconditions", "Inputs", "Instructions", "Business rules", "Allowed tools",
                     "Prohibited actions", "Approval requirements", "Expected output", "Exception handling", "Examples"]
PROMPT_SECTIONS = {"instruction": ["Instructions", "Business rules", "Expected output"],
                   "rules": ["Business rules"], "guardrail": ["Instructions"], "reference": ["Instructions"]}
MAX_PROMPT_CHARS = 24_000      # hard cap on composed skill text per LLM call (no unbounded context)
MAX_FILE_BYTES = 64_000        # per SKILL.md / reference / template / example file
ID_RE = re.compile(r"^SKL-(SA|PR|PL)-\d{2}$")
SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
REQ_RE = re.compile(r"^(SA|PR)-(FR|BR)-\d{2}$|^P-\d{2}(\s§\d+)?$|^OQ-\d{2}$|^PR-FR-\d{2}$")


# ------------------------------------------------------------------ metadata
class Binding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    capability: str
    purpose: str | None = None  # LLM purpose (gateway) for instruction skills


class EvalSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset: str
    min_accuracy: float = Field(ge=0, le=1)


class EscalationSpec(BaseModel):
    """Opt-in, single-step escalation to a stronger alias when a VALID result reports low confidence."""
    model_config = ConfigDict(extra="forbid")
    to: str
    below_confidence: float


class SkillMeta(BaseModel):
    model_config = ConfigDict(extra="forbid", protected_namespaces=())
    id: str
    name: str
    version: str
    description: str = Field(min_length=20, max_length=400)
    kind: Literal["instruction", "rules", "guardrail", "template", "reference"]
    agents: list[Literal["AG-02", "AG-04"]] = Field(min_length=1)
    requirement_ids: list[str] = Field(min_length=1)
    owner: str
    bindings: list[Binding] = Field(default_factory=list)
    always_include_for: list[str] = Field(default_factory=list)
    includes: list[str] = Field(default_factory=list)
    allowed_tools: list[str] = Field(default_factory=list)
    model_tier: Literal["fast", "strong"] | None = None  # DEPRECATED: use model_alias (fast -> fast-model, strong -> standard-model)
    # Model routing (app/platform/model_routing.py, docs/architecture/model-routing.md). Aliases, never model ids:
    # the gateway maps aliases to the actual Claude models, so a model change never edits a skill.
    model_alias: str | None = None                # preferred alias
    allowed_model_aliases: list[str] = Field(default_factory=list)  # every alias this skill may run on (default: preferred only)
    fallback_aliases: list[str] = Field(default_factory=list)       # permitted availability fallbacks (stronger only)
    escalation: EscalationSpec | None = None
    max_output_tokens: int | None = Field(None, ge=256, le=64000)   # per model call
    max_duration_s: int | None = Field(None, ge=5, le=600)          # whole call incl. retries/fallback
    output_model: str | None = None   # "module:Class" - the Pydantic schema the model output must match
    output_schema: str | None = None  # exported JSON Schema of output_model (contract file)
    prompt_examples: str | None = None
    templates: list[str] = Field(default_factory=list)
    references: list[str] = Field(default_factory=list)
    approval_actions: list[str] = Field(default_factory=list)
    required: bool = False
    min_runtime: str = "1.0"
    eval: EvalSpec | None = None

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not ID_RE.match(v):
            raise ValueError("id must look like SKL-SA-01 / SKL-PR-01 / SKL-PL-01")
        return v

    @field_validator("version")
    @classmethod
    def _ver(cls, v: str) -> str:
        if not SEMVER_RE.match(v):
            raise ValueError("version must be semver MAJOR.MINOR.PATCH")
        return v

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not re.match(r"^[a-z][a-z0-9-]{2,59}$", v):
            raise ValueError("name must be kebab-case")
        return v

    @field_validator("requirement_ids")
    @classmethod
    def _reqs(cls, v: list[str]) -> list[str]:
        bad = [r for r in v if not REQ_RE.match(r)]
        if bad:
            raise ValueError(f"unrecognised requirement ids {bad}")
        return v

    @property
    def major(self) -> int:
        return int(self.version.split(".")[0])


@dataclass
class Skill:
    meta: SkillMeta
    dir: Path
    path: Path
    _cache: dict[str, Any] = field(default_factory=dict, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def id(self) -> str:
        return self.meta.id

    @property
    def ref(self) -> str:
        return f"{self.meta.id}@{self.meta.version}"

    def _read(self, rel: str | None = None) -> str:
        p = self.path if rel is None else (self.dir / rel).resolve()
        if rel is not None and self.dir.resolve() not in p.parents:
            raise ToolError(f"{self.id}: path escapes skill folder", code="SKILL_INVALID")
        st = p.stat()
        if st.st_size > MAX_FILE_BYTES:
            raise ToolError(f"{self.id}: {p.name} exceeds {MAX_FILE_BYTES} bytes", code="SKILL_INVALID")
        key = f"{p}|{st.st_mtime_ns}"
        with self._lock:
            if key not in self._cache:
                self._cache = {k: v for k, v in self._cache.items() if not k.startswith(f"{p}|")}
                self._cache[key] = p.read_text(encoding="utf-8")
            return self._cache[key]

    def content_hash(self) -> str:
        return hashlib.sha256(self._read().encode("utf-8")).hexdigest()

    def sections(self) -> dict[str, str]:
        """Body sections (loaded on demand; cached by mtime)."""
        return parse_sections(split_front_matter(self._read())[1])

    def section(self, name: str) -> str:
        return self.sections().get(name, "")

    def reference(self, name: str) -> str:
        rel = f"references/{name}"
        if rel not in self.meta.references:
            raise ToolError(f"{self.id}: unknown reference {name}", code="SKILL_RESOURCE_NOT_FOUND")
        return self._read(rel)

    def reference_data(self, name: str) -> Any:
        return yaml.safe_load(self.reference(name))

    def template(self, name: str) -> str:
        rel = f"templates/{name}"
        if rel not in self.meta.templates:
            raise ToolError(f"{self.id}: unknown template {name}", code="SKILL_RESOURCE_NOT_FOUND")
        return self._read(rel)

    def examples(self) -> str:
        return self._read(self.meta.prompt_examples) if self.meta.prompt_examples else ""


# ------------------------------------------------------------------ parsing
def split_front_matter(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        raise ValueError("SKILL.md must start with YAML front matter ('---')")
    end = text.find("\n---", 3)
    if end < 0:
        raise ValueError("unterminated front matter")
    fm = yaml.safe_load(text[3:end]) or {}
    if not isinstance(fm, dict):
        raise ValueError("front matter must be a mapping")
    return fm, text[end + 4:].lstrip("\n")


def read_front_matter(path: Path) -> dict:
    """Reads only the front matter lines (progressive loading: bodies are not read at discovery)."""
    lines: list[str] = []
    with path.open(encoding="utf-8") as fh:
        first = fh.readline()
        if first.strip() != "---":
            raise ValueError("SKILL.md must start with YAML front matter ('---')")
        for n, line in enumerate(fh):
            if line.strip() == "---":
                break
            if n > 200:
                raise ValueError("front matter longer than 200 lines")
            lines.append(line)
        else:
            raise ValueError("unterminated front matter")
    fm = yaml.safe_load("".join(lines)) or {}
    if not isinstance(fm, dict):
        raise ValueError("front matter must be a mapping")
    return fm


def parse_sections(body: str) -> dict[str, str]:
    out: dict[str, str] = {}
    cur: str | None = None
    buf: list[str] = []
    for line in body.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            if cur is not None:
                out[cur] = "\n".join(buf).strip()
            cur, buf = m.group(1), []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        out[cur] = "\n".join(buf).strip()
    return out


# ------------------------------------------------------------------ registry
class SkillRegistry:
    def __init__(self, root: Path):
        self.root = root
        self.skills: dict[str, Skill] = {}
        self.errors: list[str] = []
        self.discover()

    def discover(self) -> None:
        self.skills, self.errors = {}, []
        if not self.root.is_dir():
            self.errors.append(f"skills directory not found: {self.root}")
            return
        for path in sorted(self.root.glob("*/SKILL.md")):
            try:
                meta = SkillMeta.model_validate(read_front_matter(path))
            except (ValueError, ValidationError, yaml.YAMLError) as exc:
                self.errors.append(f"{path.parent.name}: {exc}".replace("\n", " ")[:600])
                continue
            if meta.name != path.parent.name:
                self.errors.append(f"{path.parent.name}: name '{meta.name}' must equal folder name")
                continue
            if meta.id in self.skills:
                self.errors.append(f"{path.parent.name}: duplicate id {meta.id}")
                continue
            if _ver_tuple(meta.min_runtime) > _ver_tuple(SKILL_RUNTIME_VERSION):
                self.errors.append(f"{meta.id}: needs skill runtime {meta.min_runtime}, this is {SKILL_RUNTIME_VERSION}")
                continue
            self.skills[meta.id] = Skill(meta=meta, dir=path.parent, path=path)

    def get(self, skill_id: str) -> Skill:
        s = self.skills.get(skill_id)
        if s is None:
            raise ToolError(f"skill {skill_id} not found or invalid", code="SKILL_NOT_FOUND", status=404, extra={"retryable": False})
        return s

    def find(self, *, purpose: str | None = None, capability: str | None = None) -> list[Skill]:
        out = []
        for s in self.skills.values():
            for b in s.meta.bindings:
                if (purpose and b.purpose == purpose) or (capability and not purpose and b.capability == capability):
                    out.append(s)
                    break
        return out

    def always_for(self, agent_id: str) -> list[Skill]:
        order = {"guardrail": 0, "rules": 1}
        return sorted((s for s in self.skills.values() if agent_id in s.meta.always_include_for),
                      key=lambda s: (order.get(s.meta.kind, 9), s.id))

    def check(self) -> list[str]:
        """Full validation against the running application (tools, capabilities, files, sections, schemas)."""
        from app.platform.runtime import CAPABILITIES
        from app.platform.tools import TOOLS, ToolKind

        errs = list(self.errors)
        for s in self.skills.values():
            m = s.meta
            try:
                fm, body = split_front_matter(s._read())
            except (ValueError, ToolError) as exc:
                errs.append(f"{m.id}: {exc}")
                continue
            secs = parse_sections(body)
            for sec in REQUIRED_SECTIONS:
                if not secs.get(sec):
                    errs.append(f"{m.id}: missing or empty section '## {sec}'")
            for rel in [*m.templates, *m.references, *(x for x in (m.output_schema, m.prompt_examples) if x),
                        *([m.eval.dataset] if m.eval else [])]:
                if not (s.dir / rel).is_file():
                    errs.append(f"{m.id}: declared file {rel} does not exist")
            present = {p.relative_to(s.dir).as_posix() for p in s.dir.rglob("*") if p.is_file() and p.name != "SKILL.md"}
            declared = {*m.templates, *m.references, *(x for x in (m.output_schema, m.prompt_examples) if x),
                        *([m.eval.dataset] if m.eval else [])}
            for extra in sorted(present - declared):
                errs.append(f"{m.id}: undeclared file {extra}")
            for t in m.allowed_tools:
                spec = TOOLS.get(t)
                if spec is None:
                    errs.append(f"{m.id}: unknown tool {t}")
                elif spec.kind is ToolKind.EXEC:
                    errs.append(f"{m.id}: execution tool {t} may not be granted to a skill")
                elif not set(m.agents) <= spec.agents and "*" not in spec.agents:
                    errs.append(f"{m.id}: tool {t} is not on the allowlist of {sorted(set(m.agents) - spec.agents)}")
            for b in m.bindings:
                cap = CAPABILITIES.get(b.capability)
                if cap is None:
                    errs.append(f"{m.id}: unknown capability {b.capability}")
                elif cap.agent_id not in m.agents:
                    errs.append(f"{m.id}: capability {b.capability} belongs to {cap.agent_id}")
            for inc in m.includes:
                if inc not in self.skills:
                    errs.append(f"{m.id}: includes unknown skill {inc}")
            if m.kind in {"guardrail", "rules"} and not m.required:
                errs.append(f"{m.id}: {m.kind} skills must be required (cannot be disabled)")
            if m.kind == "instruction":
                from app.platform import model_routing

                errs.extend(model_routing.validate(m.id, m.model_alias, m.model_tier, m.allowed_model_aliases, m.fallback_aliases,
                                                   m.escalation.model_dump() if m.escalation else None))
                if m.escalation and not _has_confidence(m.output_model):
                    errs.append(f"{m.id}: escalation needs an output model with a numeric `confidence` field")
                if not ((m.model_alias or m.model_tier) and m.output_model and any(b.purpose for b in m.bindings)):
                    errs.append(f"{m.id}: instruction skills need model_alias, output_model and a purpose binding")
                elif m.output_schema:
                    model = load_model(m.output_model)
                    on_disk = json.loads((s.dir / m.output_schema).read_text(encoding="utf-8"))
                    if on_disk != model.model_json_schema():
                        errs.append(f"{m.id}: {m.output_schema} is out of date with {m.output_model}")
            if m.kind == "template" and not m.templates:
                errs.append(f"{m.id}: template skills must declare templates")
            for tpl in m.templates:
                if (s.dir / tpl).is_file() and re.search(r"\d", (s.dir / tpl).read_text(encoding="utf-8")):
                    errs.append(f"{m.id}: {tpl} contains literal digits; numbers must come from code-computed values")
        purposes: dict[str, str] = {}
        for s in self.skills.values():
            for b in s.meta.bindings:
                if b.purpose:
                    if b.purpose in purposes:
                        errs.append(f"purpose {b.purpose} bound by both {purposes[b.purpose]} and {s.id}")
                    purposes[b.purpose] = s.id
        return errs


def _ver_tuple(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split("."))


def load_model(dotted: str) -> type[BaseModel]:
    import importlib

    mod, _, cls = dotted.partition(":")
    return getattr(importlib.import_module(mod), cls)


def _has_confidence(dotted: str | None) -> bool:
    if not dotted:
        return False
    f = load_model(dotted).model_fields.get("confidence")
    return f is not None and f.annotation in (float, int, float | None)


_registry: SkillRegistry | None = None
_reg_lock = threading.Lock()


def registry() -> SkillRegistry:
    global _registry
    with _reg_lock:
        if _registry is None:
            _registry = SkillRegistry(get_settings().skills_dir)
            for e in _registry.errors:
                log.error("skill discovery: %s", e)
        return _registry


def reset_registry(root: Path | None = None) -> SkillRegistry:
    global _registry
    with _reg_lock:
        _registry = SkillRegistry(root or get_settings().skills_dir)
        return _registry


# ------------------------------------------------------------------ controls
def is_enabled(db: Session, skill_id: str) -> bool:
    from app.models.platform import SkillControl

    row = db.get(SkillControl, skill_id)
    return row is None or row.enabled


def set_enabled(db: Session, skill_id: str, enabled: bool, actor: str, reason: str | None) -> None:
    from app.models.platform import SkillControl
    from app.platform import audit

    s = registry().get(skill_id)
    if not enabled and s.meta.required:
        raise ToolError(f"{skill_id} is a {s.meta.kind} skill and cannot be disabled", code="SKILL_REQUIRED", status=409)
    row = db.get(SkillControl, skill_id)
    if row is None:
        row = SkillControl(skill_id=skill_id, enabled=enabled, reason=reason, created_by=actor)
        db.add(row)
    else:
        row.enabled, row.reason, row.updated_by = enabled, reason, actor
        row.row_version += 1
    audit.record(db, actor, "skill.enabled" if enabled else "skill.disabled", "skill", skill_id,
                 {"version": s.meta.version, "reason": reason})
    db.flush()


# ------------------------------------------------------------------ selection
def select(db: Session, agent_id: str, *, skill_id: str | None = None, purpose: str | None = None,
           capability: str | None = None, major: int | None = None) -> Skill:
    reg = registry()
    if skill_id:
        s = reg.get(skill_id)
    else:
        found = reg.find(purpose=purpose, capability=capability)
        if not found:
            raise ToolError(f"no skill bound to {purpose or capability}", code="SKILL_NOT_FOUND", status=404, extra={"retryable": False})
        mine = [x for x in found if agent_id in x.meta.agents]
        if not mine:
            raise ToolError(f"{agent_id} may not use {found[0].id} ({purpose or capability})", code="SKILL_AGENT_MISMATCH", status=403,
                            extra={"retryable": False})
        s = mine[0]
    if agent_id not in s.meta.agents:
        raise ToolError(f"{agent_id} may not use {s.id}", code="SKILL_AGENT_MISMATCH", status=403, extra={"retryable": False})
    if major is not None and s.meta.major != major:
        raise ToolError(f"{s.id} v{s.meta.version} is not compatible with the caller (expects v{major}.x)",
                        code="SKILL_VERSION_INCOMPATIBLE", status=409, extra={"retryable": False})
    if not is_enabled(db, s.id):
        raise ToolError(f"{s.id} {s.meta.name} is disabled by an administrator", code="SKILL_DISABLED", status=409,
                        extra={"retryable": False})
    return s


# ------------------------------------------------------------------ prompt composition
@dataclass
class Prompt:
    primary: Skill
    system: str
    tier: str  # deprecated label kept for compatibility; routing uses `route`
    skills: list[str]  # "SKL-x@ver" in prompt order

    @property
    def route(self):
        from app.platform import model_routing

        return model_routing.resolve(self.primary.meta)

    @property
    def included(self) -> list[str]:
        return [r for r in self.skills if not r.startswith(self.primary.id + "@")]


def build_prompt(db: Session, agent_id: str, purpose: str, *, major: int | None = None) -> Prompt:
    """Guardrails -> agent rules -> includes -> the bound skill's prompt sections and few-shots. Only the
    prompt sections are used (not triggers, tools, examples prose), and the total is capped."""
    reg = registry()
    primary = select(db, agent_id, purpose=purpose, major=major)
    if primary.meta.kind != "instruction":
        raise ToolError(f"{primary.id} is not an instruction skill", code="SKILL_INVALID")
    ordered: list[Skill] = []
    for s in [*reg.always_for(agent_id), *(reg.get(i) for i in primary.meta.includes), primary]:
        if s not in ordered:
            ordered.append(s)
    parts: list[str] = []
    for s in ordered:
        if s is not primary and not is_enabled(db, s.id):
            raise ToolError(f"{s.id} is disabled", code="SKILL_DISABLED", extra={"retryable": False})
        secs = s.sections()
        for name in PROMPT_SECTIONS[s.meta.kind]:
            if secs.get(name):
                parts.append(f"## {name} [{s.ref} {s.meta.name}]\n{secs[name]}")
        if s is primary and s.meta.prompt_examples:
            parts.append(f"## Worked examples [{s.ref}]\n{s.examples()}")
    system = "\n\n".join(parts)
    if len(system) > MAX_PROMPT_CHARS:
        raise ToolError(f"composed skill prompt for {purpose} is {len(system)} chars (cap {MAX_PROMPT_CHARS})",
                        code="PROMPT_TOO_LARGE", extra={"retryable": False})
    tier = primary.meta.model_tier or ("fast" if (primary.meta.model_alias or "fast-model") == "fast-model" else "strong")
    return Prompt(primary=primary, system=system, tier=tier, skills=[s.ref for s in ordered])


# ------------------------------------------------------------------ execution scope and tracing
@dataclass
class SkillRun:
    skill: Skill
    agent_id: str
    capability: str | None
    purpose: str | None
    task_id: str | None
    included: list[str] = field(default_factory=list)
    tools_invoked: list[str] = field(default_factory=list)
    tools_denied: list[str] = field(default_factory=list)
    provider: str | None = None
    model: str | None = None
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def allowed_tools(self) -> set[str]:
        return set(self.skill.meta.allowed_tools)

    def record_llm(self, provider: str, model: str, tokens: tuple[int, int]) -> None:
        self.provider, self.model = provider, model
        self.llm_calls += 1
        self.input_tokens += tokens[0]
        self.output_tokens += tokens[1]


_stack: contextvars.ContextVar[tuple[SkillRun, ...]] = contextvars.ContextVar("skill_stack", default=())
_unsaved: contextvars.ContextVar[list[tuple[str, dict]] | None] = contextvars.ContextVar("skill_unsaved", default=None)


def current() -> SkillRun | None:
    st = _stack.get()
    return st[-1] if st else None


@contextmanager
def execute(db: Session, agent_id: str, skill: Skill | str, *, capability: str | None = None, purpose: str | None = None,
            task_id: str | None = None, included: list[str] | None = None) -> Iterator[SkillRun]:
    """Runs a block as one execution of ``skill``: tool calls are restricted to the skill allowlist and the
    execution is traced (agent, skill, version, workflow, trace, model, tools, duration, status, tokens)."""
    s = skill if isinstance(skill, Skill) else select(db, agent_id, skill_id=skill)
    if agent_id not in s.meta.agents:
        raise ToolError(f"{agent_id} may not use {s.id}", code="SKILL_AGENT_MISMATCH", status=403)
    run = SkillRun(skill=s, agent_id=agent_id, capability=capability, purpose=purpose, task_id=task_id, included=included or [])
    token = _stack.set((*_stack.get(), run))
    t0 = time.monotonic()
    status, code = "ok", None
    try:
        yield run
    except ToolError as exc:
        status, code = "error", exc.code
        raise
    except Exception as exc:
        status, code = "error", type(exc).__name__[:40]
        raise
    finally:
        _stack.reset(token)
        row = _row(db, run, status, code, int((time.monotonic() - t0) * 1000))
        if status == "ok":
            from app.models.platform import SkillExecution

            db.add(SkillExecution(**row))
        else:
            # The capability's transaction is usually rolled back after an error; keep the trace so the
            # runtime can persist it after the rollback (see persist_unsaved()).
            pending = _unsaved.get()
            if pending is None:
                pending = []
                _unsaved.set(pending)
            pending.append((_session_token(db), row))


def _row(db: Session, run: SkillRun, status: str, code: str | None, ms: int) -> dict:
    from app.models.platform import Task

    wf = None
    if run.task_id:
        t = db.get(Task, run.task_id)
        wf = t.workflow_id if t else None
    return {"skill_id": run.skill.id, "skill_name": run.skill.meta.name, "skill_version": run.skill.meta.version,
            "skill_hash": run.skill.content_hash(), "included": run.included, "agent_id": run.agent_id,
            "capability": run.capability, "purpose": run.purpose, "task_id": run.task_id, "workflow_id": wf,
            "trace_id": trace_id_var.get(), "provider": run.provider, "model": run.model, "llm_calls": run.llm_calls,
            "tools_invoked": run.tools_invoked, "tools_denied": run.tools_denied, "input_tokens": run.input_tokens,
            "output_tokens": run.output_tokens, "duration_ms": ms, "status": status, "error_code": code}


def _session_token(db: Session) -> str:
    import uuid

    return db.info.setdefault("skills_session_token", uuid.uuid4().hex)  # id() can be reused after GC


def persist_unsaved(db: Session) -> int:
    """Called by the task runtime after a rollback: writes traces of skill executions that failed."""
    from app.models.platform import SkillExecution

    pending = _unsaved.get() or []
    mine = [r for sid, r in pending if sid == _session_token(db)]  # traces of other (finished) sessions are not mixed in
    for r in mine:
        db.add(SkillExecution(**r))
    _unsaved.set([])
    return len(mine)


def check_tool(tool_id: str) -> str | None:
    """Called by tools.call: returns a denial reason when the active skill does not allow the tool."""
    run = current()
    if run is None:
        return None
    if tool_id not in run.allowed_tools:
        run.tools_denied.append(tool_id)
        return f"skill {run.skill.id} does not allow tool {tool_id}"
    run.tools_invoked.append(tool_id)
    return None


# ------------------------------------------------------------------ convenience wrappers used by agents
def structured(db: Session, *, agent_id: str, purpose: str, content: str, schema: type[T], fixture: Callable[[str], T],
               task_id: str | None = None, capability: str | None = None, major: int | None = 1,
               tools: list[str] | None = None) -> tuple[T, dict]:
    """LLM call whose system prompt is composed from skills. The skill's declared output model must be the
    schema used, so a skill cannot silently change the contract. The model alias comes from the skill's routing
    declaration (model_routing.resolve). `tools` (read tool ids) are offered only if the skill allows them."""
    from app.platform import llm

    p = build_prompt(db, agent_id, purpose, major=major)
    declared = p.primary.meta.output_model
    if declared != f"{schema.__module__}:{schema.__name__}":
        raise ToolError(f"{p.primary.id} declares output {declared}, caller uses {schema.__name__}", code="SKILL_SCHEMA_MISMATCH",
                        extra={"retryable": False})
    with execute(db, agent_id, p.primary, capability=capability, purpose=purpose, task_id=task_id, included=p.included):
        out, meta = llm.structured(db, purpose=purpose, route=p.route, instructions=p.system, content=content, schema=schema,
                                   fixture=fixture, agent_id=agent_id, task_id=task_id, skill_versions=p.skills, tools=tools)
    return out, {**meta, "skills": p.skills}


_PLACEHOLDER = re.compile(r"\$\{?([a-z_][a-z0-9_]*)\}?")


def render(db: Session, agent_id: str, skill_id: str, template: str, values: dict[str, Any], *, major: int | None = 1,
           capability: str | None = None, task_id: str | None = None) -> str:
    """Fills a template skill with code-computed values (string.Template). Templates hold no numbers of
    their own; every number in the result comes from ``values``. Missing values are an error, not blank."""
    s = select(db, agent_id, skill_id=skill_id, major=major)
    text = s.template(template)
    try:
        out = string.Template(text).substitute({k: ("" if v is None else str(v)) for k, v in values.items()})
    except KeyError as exc:
        raise ToolError(f"{s.id}/{template}: value {exc} not provided", code="TEMPLATE_VALUE_MISSING", extra={"retryable": False}) from exc
    run = current()
    if run is not None and run.skill.id == s.id:
        return out.strip() + "\n"
    with execute(db, agent_id, s, capability=capability, purpose=f"template:{template}", task_id=task_id):
        return out.strip() + "\n"


def template_fields(text: str) -> set[str]:
    return set(_PLACEHOLDER.findall(text))


# ------------------------------------------------------------------ command line: check / export-schemas / list
def _load_agents() -> None:
    import app.agents.procurement.capabilities  # noqa: F401
    import app.agents.sales.capabilities  # noqa: F401
    import app.agents.stubs.peers  # noqa: F401
    import app.agents.tool_registry  # noqa: F401


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="Runtime skill tools")
    ap.add_argument("command", choices=["check", "export-schemas", "list"])
    a = ap.parse_args(argv)
    _load_agents()
    reg = reset_registry()
    if a.command == "export-schemas":
        for s in reg.skills.values():
            if s.meta.output_model and s.meta.output_schema:
                path = s.dir / s.meta.output_schema
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(load_model(s.meta.output_model).model_json_schema(), indent=2) + "\n", encoding="utf-8")
                print(f"wrote {path.relative_to(reg.root.parent)}")
        return 0
    if a.command == "list":
        for s in sorted(reg.skills.values(), key=lambda x: x.id):
            print(f"{s.id}  {s.meta.version:7} {s.meta.kind:11} {','.join(s.meta.agents):13} {s.meta.name}")
        return 0
    errs = reg.check()
    for e in errs:
        print(f"ERROR {e}")
    print(f"{len(reg.skills)} skill(s), {len(errs)} error(s)")
    return 1 if errs else 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
