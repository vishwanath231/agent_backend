"""MA-1: export the attribution columns of agent_runs as JSONL for the administrator reconciliation
(../litellm-gateway/scripts/c2_reconcile.py --steps). Read-only (READ ONLY transaction). Ids, counts, cost and status
only: no prompt, response, prompt hash, document text or credential.

    python scripts/export_attribution.py [--since yyyy-mm-dd] [--task TSK-...] > runs.jsonl
"""
from __future__ import annotations

import _bootstrap  # noqa: F401  (makes `app` importable when run as scripts/export_attribution.py, e.g. in the image)

import json
import sys
from datetime import date, datetime, time, timezone

from sqlalchemy import select, text

FIELDS = ("id", "step_id", "task_id", "agent_id", "purpose", "skill_id", "provider", "model_alias", "model", "route",
          "routed_from", "retries", "status", "error_category", "gateway_call_id", "input_tokens", "output_tokens",
          "cost_inr", "latency_ms", "trace_id", "created_at")


def main(argv: list[str]) -> int:
    from app.db import SessionLocal
    from app.models.platform import AgentRun

    q = select(AgentRun).order_by(AgentRun.id)
    if "--since" in argv:
        d = date.fromisoformat(argv[argv.index("--since") + 1])
        q = q.where(AgentRun.created_at >= datetime.combine(d, time.min, tzinfo=timezone.utc))
    if "--task" in argv:
        q = q.where(AgentRun.task_id == argv[argv.index("--task") + 1])
    with SessionLocal() as db:
        db.execute(text("SET TRANSACTION READ ONLY"))
        for r in db.execute(q).scalars():
            row = {f: getattr(r, f) for f in FIELDS}
            row["cost_inr"] = float(row["cost_inr"] or 0)
            row["created_at"] = row["created_at"].isoformat() if row["created_at"] else None
            sys.stdout.write(json.dumps(row) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
