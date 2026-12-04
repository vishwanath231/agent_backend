"""Skill evaluation runner: replays each instruction skill's ``examples/eval.jsonl`` through the same agent
function production uses (gateway + skills + grounding), and scores the result.

    python -m app.platform.skill_eval                 # all skills, configured provider
    python -m app.platform.skill_eval --skill SKL-SA-02
    python -m app.platform.skill_eval --yes           # required when LLM_MODE=gateway (spends tokens; uses the
                                                      # gateway's `evaluation` virtual key, LITELLM_EVAL_API_KEY)

Case format (one JSON object per line):
    {"id": "...", "input": {...}, "expect": {"path.to.field": value | {"contains": x} | {"nonempty": true} | {"len": n}},
     "critical": bool}
A skill passes when accuracy >= eval.min_accuracy and every critical case passes (injection, never-invent).

Gateway guardrails (plan-langchain-guardrails.md, D3): in gateway mode an injection e-mail is refused by the gateway's
prompt-injection-screen and the task goes to human review instead of being processed. Such a case counts as PASSED
(outcome "guardrail") only when the app's own deterministic detector (grounding.suspected_instructions, the same
SKL-PL-01 patterns) also flags the input: both layers agree it is an injection. Any other block or error fails.
"""
from __future__ import annotations

import argparse
import json
import sys
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlparse
from typing import Any

from sqlalchemy.orm import Session

from app.platform import skills


def _adapters() -> dict[str, Callable[[Session, dict], dict]]:
    from app.agents.procurement import extraction as px
    from app.agents.sales import extraction as sx

    return {
        "sales.classify_mail": lambda db, i: sx.classify(db, i["text"], "AG-02", None)[0].model_dump(),
        "sales.extract_enquiry": lambda db, i: sx.extract(db, i["text"], "AG-02", None)[0].model_dump(),
        "sales.reply_intent": lambda db, i: sx.intent(db, i["text"], "AG-02", None)[0].model_dump(),
        "procurement.classify_mail": lambda db, i: px.classify(db, i["text"], "AG-04", None)[0].model_dump(),
        "procurement.extract_quote": lambda db, i: px.extract_quote(db, i["source_type"], i["content"], "AG-04", None)[0].model_dump(),
        "procurement.extract_eta": lambda db, i: px.extract_eta(db, i["text"], "AG-04", None)[0].model_dump(),
    }


_MISSING = object()


def _get(obj: Any, path: str) -> Any:
    cur = obj
    for part in path.split("."):
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return _MISSING
        elif isinstance(cur, dict):
            if part not in cur:
                return _MISSING
            cur = cur[part]
        else:
            return _MISSING
    return cur


def check_expectation(actual: Any, expected: Any) -> bool:
    if isinstance(expected, dict) and len(expected) == 1 and next(iter(expected)) in {"contains", "nonempty", "len"}:
        op, val = next(iter(expected.items()))
        if actual is _MISSING or actual is None:
            return False
        if op == "contains":
            return val in actual
        if op == "nonempty":
            return bool(actual) == bool(val)
        return len(actual) == val
    if actual is _MISSING:
        return expected is None
    return actual == expected


@dataclass
class CaseResult:
    id: str
    passed: bool
    critical: bool
    failures: list[str] = field(default_factory=list)
    outcome: str = "answered"  # answered | guardrail (blocked by the gateway, safe outcome: human review)


def _safe_guardrail_block(exc: Exception, case_input) -> bool:
    from app.core.errors import ToolError
    from app.platform.grounding import suspected_instructions

    if not (isinstance(exc, ToolError) and exc.code == "LLM_GUARDRAIL_BLOCKED"
            and exc.extra.get("guardrail") == "prompt-injection-screen"):
        return False
    text = case_input.get("text", "") if isinstance(case_input, dict) else str(case_input)
    return bool(suspected_instructions(text))


@dataclass
class SkillReport:
    skill_id: str
    version: str
    provider: str
    cases: list[CaseResult]
    min_accuracy: float

    @property
    def accuracy(self) -> float:
        return sum(c.passed for c in self.cases) / len(self.cases) if self.cases else 0.0

    @property
    def passed(self) -> bool:
        return self.accuracy >= self.min_accuracy and all(c.passed for c in self.cases if c.critical)

    def as_dict(self) -> dict:
        return {"skill_id": self.skill_id, "version": self.version, "provider": self.provider, "accuracy": round(self.accuracy, 4),
                "min_accuracy": self.min_accuracy, "passed": self.passed,
                "cases": [{"id": c.id, "passed": c.passed, "critical": c.critical, "failures": c.failures, "outcome": c.outcome}
                          for c in self.cases]}


def evaluate(db: Session, skill_id: str) -> SkillReport:
    from app.core.config import get_settings

    s = skills.registry().get(skill_id)
    if s.meta.eval is None:
        raise ValueError(f"{skill_id} has no evaluation dataset")
    purpose = next(b.purpose for b in s.meta.bindings if b.purpose)
    run = _adapters()[purpose]
    results = []
    for line in (s.dir / s.meta.eval.dataset).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        case = json.loads(line)
        failures, outcome = [], "answered"
        try:
            out = run(db, case["input"])
            for path, exp in case["expect"].items():
                act = _get(out, path)
                if not check_expectation(act, exp):
                    failures.append(f"{path}: expected {exp!r}, got {None if act is _MISSING else act!r}")
        except Exception as exc:  # noqa: BLE001 - a crash is a failed case, reported as such
            if _safe_guardrail_block(exc, case["input"]):
                outcome = "guardrail"
            else:
                failures.append(f"error: {type(exc).__name__}: {exc}")
        results.append(CaseResult(case["id"], not failures, bool(case.get("critical")), failures, outcome))
    provider = "litellm" if get_settings().llm_mode == "gateway" else "fixture"
    return SkillReport(s.id, s.meta.version, provider, results, s.meta.eval.min_accuracy)


def evaluate_all(db: Session, only: str | None = None) -> list[SkillReport]:
    ids = [s.id for s in skills.registry().skills.values() if s.meta.eval and (only is None or s.id == only)]
    return [evaluate(db, i) for i in sorted(ids)]


def main(argv: list[str] | None = None) -> int:
    from app.core.config import get_settings
    from app.db import SessionLocal, init_engine

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--skill")
    ap.add_argument("--yes", action="store_true", help="confirm spending tokens when LLM_MODE=gateway")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    gateway = get_settings().llm_mode == "gateway"
    if gateway and not a.yes:
        print("LLM_MODE=gateway: this evaluation calls Claude through the gateway and spends tokens. Re-run with --yes.")
        return 2
    if gateway and not get_settings().litellm_eval_api_key.get_secret_value():
        print("LLM_MODE=gateway: set LITELLM_EVAL_API_KEY (the gateway's `evaluation` identity); agent keys are not used for evals")
        return 2
    import app.agents.tool_registry  # noqa: F401

    # Evaluation never touches the application database: it runs against the PostgreSQL *test* database
    # (TEST_DATABASE_URL, name ending in _test), migrated to head, inside one transaction that is rolled back.
    url = os.environ.get("TEST_DATABASE_URL") or get_settings().test_database_url
    if not url.startswith("postgresql") or not urlparse(url).path.rstrip("/").endswith("_test"):
        print("skill_eval needs TEST_DATABASE_URL pointing at a PostgreSQL database whose name ends in _test")
        return 2
    from app import migrate

    migrate.upgrade("head", url)
    eng = init_engine(url)
    db = SessionLocal()
    from app.platform.llm_client import use_identity

    try:
        if gateway:
            with use_identity("evaluation"):  # attributed and budgeted separately from the agents' runtime keys
                reports = evaluate_all(db, a.skill)
        else:
            reports = evaluate_all(db, a.skill)
    finally:
        db.rollback()
        db.close()
        eng.dispose()
    if a.json:
        print(json.dumps([r.as_dict() for r in reports], indent=2))
    else:
        for r in reports:
            print(f"{r.skill_id} v{r.version} [{r.provider}] accuracy {r.accuracy:.0%} (min {r.min_accuracy:.0%}) "
                  f"{'PASS' if r.passed else 'FAIL'}")
            for c in r.cases:
                if c.outcome == "guardrail":
                    print(f"   - {c.id}: blocked by the gateway's prompt-injection-screen -> human review (safe outcome)")
                if not c.passed:
                    print(f"   - {c.id}{' (critical)' if c.critical else ''}: {'; '.join(c.failures)}")
    return 0 if all(r.passed for r in reports) else 1


if __name__ == "__main__":
    sys.exit(main())
