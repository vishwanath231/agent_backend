"""AI usage and cost API (/api/v1/usage): totals, IST day buckets, breakdown shares, per-task run grouping, RBAC."""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from app.core.timeutil import IST
from app.db import SessionLocal
from app.models.platform import AgentRun


def _run(at: datetime, cost: str, purpose="sales.extract_enquiry", model="claude-haiku-5-5", agent="AG-02", task="TSK-T-1",
         status="ok", tin=1000, tout=100, latency=1200, trace="trc-u-1"):
    return AgentRun(task_id=task, agent_id=agent, purpose=purpose, provider="fixture", model=model, prompt_hash="0" * 64,
                    input_tokens=tin, output_tokens=tout, cost_inr=Decimal(cost), latency_ms=latency, status=status,
                    trace_id=trace, created_at=at)


def _seed():
    t = datetime(2026, 12, 7, 9, 0, tzinfo=IST)  # the harness clock is 07-Dec-2026 09:30 IST
    with SessionLocal() as db:
        db.query(AgentRun).delete()
        db.add_all([
            _run(t, "1.5000"),
            _run(t + timedelta(minutes=1), "0.5000", purpose="sales.classify_mail", task="TSK-T-1"),
            _run(t - timedelta(days=1), "2.0000", purpose="procurement.extract_quote", model="claude-sonnet-5-5", agent="AG-04",
                 task="TSK-T-2", trace="trc-u-2"),
            _run(t - timedelta(days=2), "1.0000", purpose="rfq_email", agent="AG-04", task="TSK-T-3", status="error", trace="trc-u-3"),
            # 00:10 IST on 06-Dec is still 05-Dec in UTC: it must land on the 06-Dec IST bucket
            _run(datetime(2026, 12, 6, 0, 10, tzinfo=IST), "0.2500", purpose="po_email", agent="AG-04", task=None, trace=None),
            _run(t - timedelta(days=30), "9.0000", task="TSK-OLD"),  # outside a 7-day window
        ])
        db.commit()


def test_summary_totals_series_and_shares(login):
    _seed()
    op = login("operator@company.example")
    r = op.get("/api/v1/usage/summary?days=7")
    assert r.status_code == 200, r.text
    s = r.json()
    assert (s["from"], s["to"], s["currency"]) == ("2026-12-01", "2026-12-07", "INR")
    t = s["totals"]
    assert t["cost"] == "5.2500" and t["cost_today"] == "2.0000"
    assert (t["calls"], t["failed"], t["failed_pct"]) == (5, 1, "20.00")
    assert t["input_tokens"] == 5000 and t["output_tokens"] == 500 and t["avg_latency_ms"] == 1200
    points = {p["date"]: p["costs"] for p in s["series"]["points"]}
    assert len(points) == 7
    assert points["2026-12-07"] == {"sales.extract_enquiry": "1.5000", "sales.classify_mail": "0.5000"}
    # po_email is the 5th feature by spend, so it is in "other"; it still lands on the 06-Dec IST day
    assert points["2026-12-06"] == {"procurement.extract_quote": "2.0000", "other": "0.2500"}
    assert points["2026-12-01"] == {}
    assert s["series"]["features"][0] == "procurement.extract_quote"
    agents = {a["key"]: a for a in s["by_agent"]}
    assert agents["AG-04"]["cost"] == "3.2500" and agents["AG-04"]["share_pct"] == "61.90"
    assert agents["AG-02"]["label"] == "Sales & CRM" and agents["AG-02"]["calls"] == 2
    models = {m["key"]: m["cost"] for m in s["by_model"]}
    assert models == {"claude-haiku-5-5": "3.2500", "claude-sonnet-5-5": "2.0000"}


def test_series_groups_small_features_as_other(login):
    t = datetime(2026, 12, 7, 9, 0, tzinfo=IST)
    with SessionLocal() as db:
        db.query(AgentRun).delete()
        db.add_all([_run(t, str(6 - i), purpose=f"f{i}", task=f"T{i}") for i in range(6)])
        db.commit()
    s = login("operator@company.example").get("/api/v1/usage/summary?days=1").json()
    assert s["series"]["features"] == ["f0", "f1", "f2", "f3", "other"]
    assert s["series"]["points"][0]["costs"]["other"] == "3.0000"  # f4 (2) + f5 (1)


def test_runs_group_calls_per_task_and_filter(login):
    _seed()
    op = login("operator@company.example")
    r = op.get("/api/v1/usage/runs?days=7").json()
    assert r["total"] == 4  # TSK-T-1 (2 calls), TSK-T-2, TSK-T-3, one call without a task
    first = r["items"][0]
    assert first["task_id"] == "TSK-T-1" and first["calls"] == 2 and first["cost"] == "2.0000"
    assert first["features"] == ["sales.classify_mail", "sales.extract_enquiry"] and first["input_tokens"] == 2000
    no_task = [i for i in r["items"] if i["task_id"] is None]
    assert len(no_task) == 1 and no_task[0]["key"].startswith("call-")
    assert op.get("/api/v1/usage/runs?status=failed").json()["items"][0]["task_id"] == "TSK-T-3"
    assert op.get("/api/v1/usage/runs?agent=AG-04").json()["total"] == 3
    assert op.get("/api/v1/usage/runs?q=sonnet").json()["items"][0]["task_id"] == "TSK-T-2"
    paged = op.get("/api/v1/usage/runs?page_size=1&page_no=2").json()
    assert len(paged["items"]) == 1 and paged["total"] == 4


def test_usage_requires_agents_read(login):
    se = login("sales.exec@company.example")
    assert se.get("/api/v1/usage/summary").status_code == 403
    assert se.get("/api/v1/usage/runs").status_code == 403
    assert login("operator@company.example").get("/api/v1/usage/summary?days=0").status_code == 422
