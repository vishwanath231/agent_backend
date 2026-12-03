"""Model routing policy: WHICH model alias a skill uses (task complexity), decided in one place.

This is not load balancing. Which physical deployment serves an alias (simple-shuffle across independent accounts) is
the gateway's job (../litellm-gateway/config.yaml). Here we only choose among three capability tiers:

    fast-model       classification, intent, simple field extraction, short summaries
    standard-model   RFQ / quotation extraction, matching assistance, drafting
    reasoning-model  complex specifications, exception analysis, ambiguity, multi-document reasoning

Each instruction skill declares its preferred alias (front matter ``model_alias``), the aliases it may use, permitted
fallbacks and an optional escalation rule. The rules enforced here:

* A fallback is only to a STRONGER alias (never fast <- standard <- reasoning), only for availability failures
  (overload, provider 5xx, timeout), never for refusals, schema failures, budget or authorisation errors, and only if
  the skill lists it. The gateway separately checks that the calling key may use it.
* Escalation (to reasoning-model) is opt-in per skill, globally switched by LLM_ESCALATION_ENABLED, happens at most
  once per call, and only on an explicit low-confidence signal from a VALID result - not on every failed extraction.
* Deterministic work (money, tax, quantities, stock, supplier scores, approvals, status transitions) is never routed
  to any model: it is code (CLAUDE.md rule 1).
"""
from __future__ import annotations

from dataclasses import dataclass, field

FAST, STANDARD, REASONING = "fast-model", "standard-model", "reasoning-model"
ALIASES = (FAST, STANDARD, REASONING)
RANK = {FAST: 0, STANDARD: 1, REASONING: 2}
# Deprecated skill front matter `model_tier` -> alias (kept so older skill versions still resolve).
TIER_TO_ALIAS = {"fast": FAST, "strong": STANDARD}

# Failure categories that justify a fallback to another alias: provider capacity only. Not timeouts (a stronger model
# is slower), not model_unavailable (a misconfigured alias must surface), never refusals/schema/budget/authorisation.
FALLBACK_ON = frozenset({"overloaded", "provider_error"})
# Categories retried in-call by the client (same alias), before any fallback is considered.
RETRY_IN_CALL = frozenset({"rate_limited", "overloaded", "provider_error", "network", "gateway_unavailable"})

DEFAULT_MAX_OUTPUT_TOKENS = 8000
DEFAULT_MAX_DURATION_S = 120


@dataclass(frozen=True)
class Escalation:
    to: str
    below_confidence: float


@dataclass(frozen=True)
class Route:
    """The resolved policy for one skill call."""

    skill_id: str
    preferred: str
    allowed: tuple[str, ...]
    fallbacks: tuple[str, ...] = ()
    escalation: Escalation | None = None
    max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS
    max_duration_s: int = DEFAULT_MAX_DURATION_S
    notes: list[str] = field(default_factory=list, compare=False)

    def fallback_for(self, alias: str, category: str, enabled: bool) -> str | None:
        """Next permitted alias after `alias` failed with `category`, or None."""
        if not enabled or category not in FALLBACK_ON:
            return None
        for fb in self.fallbacks:
            if RANK[fb] > RANK[alias] and fb in self.allowed:
                return fb
        return None

    def escalation_for(self, confidence: float | None, enabled: bool, already: bool) -> str | None:
        if not enabled or already or self.escalation is None or confidence is None:
            return None
        if confidence < self.escalation.below_confidence and self.escalation.to in self.allowed:
            return self.escalation.to
        return None


def validate(skill_id: str, preferred: str | None, tier: str | None, allowed: list[str], fallbacks: list[str],
             escalation: dict | None) -> list[str]:
    """Errors in a skill's routing declaration (used by the skill registry check)."""
    errs = []
    pref = preferred or TIER_TO_ALIAS.get(tier or "")
    if pref is None:
        return [f"{skill_id}: instruction skills need model_alias (or the deprecated model_tier)"]
    allowed_set = set(allowed) or {pref}
    for a in [pref, *allowed_set, *fallbacks]:
        if a not in RANK:
            errs.append(f"{skill_id}: unknown model alias {a!r} (one of {', '.join(ALIASES)})")
    if errs:
        return errs
    if pref not in allowed_set:
        errs.append(f"{skill_id}: model_alias {pref} is not in allowed_model_aliases")
    for fb in fallbacks:
        if RANK[fb] <= RANK[pref]:
            errs.append(f"{skill_id}: fallback {fb} is not stronger than {pref} (no downgrade fallbacks)")
        if fb not in allowed_set:
            errs.append(f"{skill_id}: fallback {fb} is not in allowed_model_aliases")
    if escalation:
        to = escalation.get("to")
        if to not in RANK or RANK[to] <= RANK[pref]:
            errs.append(f"{skill_id}: escalation target must be a stronger alias than {pref}")
        elif to not in allowed_set:
            errs.append(f"{skill_id}: escalation target {to} is not in allowed_model_aliases")
        c = escalation.get("below_confidence")
        if not isinstance(c, (int, float)) or not 0 < c < 1:
            errs.append(f"{skill_id}: escalation.below_confidence must be between 0 and 1")
    return errs


def resolve(meta) -> Route:
    """Route for a skill (SkillMeta). Assumes validate() passed at registry load."""
    pref = meta.model_alias or TIER_TO_ALIAS[meta.model_tier or "fast"]
    allowed = tuple(meta.allowed_model_aliases or [pref])
    esc = Escalation(meta.escalation.to, meta.escalation.below_confidence) if meta.escalation else None
    return Route(skill_id=meta.id, preferred=pref, allowed=allowed, fallbacks=tuple(meta.fallback_aliases or ()),
                 escalation=esc, max_output_tokens=meta.max_output_tokens or DEFAULT_MAX_OUTPUT_TOKENS,
                 max_duration_s=meta.max_duration_s or DEFAULT_MAX_DURATION_S)


def policy_table(registry) -> list[dict]:
    """The effective routing of every instruction skill (platform admin screen, docs)."""
    rows = []
    for s in sorted(registry.skills.values(), key=lambda x: x.id):
        if s.meta.kind != "instruction":
            continue
        r = resolve(s.meta)
        rows.append({"skill_id": s.id, "skill_name": s.meta.name, "version": s.meta.version, "agents": s.meta.agents,
                     "purposes": [b.purpose for b in s.meta.bindings if b.purpose], "preferred": r.preferred,
                     "allowed": list(r.allowed), "fallbacks": list(r.fallbacks),
                     "escalation": {"to": r.escalation.to, "below_confidence": r.escalation.below_confidence} if r.escalation else None,
                     "max_output_tokens": r.max_output_tokens, "max_duration_s": r.max_duration_s})
    return rows
