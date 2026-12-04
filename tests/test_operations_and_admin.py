"""Operations & Cost (GET /api/v1/usage/operations and the summary/run-log additions) and platform_admin visibility
(ADR-022): Admin reads every business module but holds no transaction, cost or financial-policy authority."""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.core.timeutil import IST
from app.db import SessionLocal
from app.models.platform import AgentRun, Approval, Task
from tests.fixtures import ENQUIRY_BODY, ENQUIRY_SUBJECT
from tests.test_xwf01_scenario import SE, SH, send_mail

ADMIN = "admin@company.example"
OP = "operator@company.example"
AUDITOR = "auditor@company.example"
T = datetime(2026, 12, 7, 9, 0, tzinfo=IST)  # harness clock: 07-Dec-2026 09:30 IST


def _task(tid, agent, status, created, started=None, finished=None, breached=None):
    return Task(id=tid, agent_id=agent, capability="test.cap", status=status, created_at=created, started_at=started,
                finished_at=finished, sla_breached_at=breached)


def _run(task, agent, cost, model="claude-haiku-5-5", status="ok", tin=1000, tout=100, skill=None, at=T):
    return AgentRun(task_id=task, agent_id=agent, purpose="p", provider="fixture", model=model, prompt_hash="0" * 64,
                    input_tokens=tin, output_tokens=tout, cost_inr=Decimal(cost), latency_ms=1000, status=status,
                    trace_id=f"trc-{task}", skill_id=skill, created_at=at)


def _seed_ops():
    with SessionLocal() as db:
        db.query(AgentRun).delete()
        db.query(Task).delete()
        db.add_all([
            _task("TSK-O-1", "AG-02", "completed", T, T, T + timedelta(seconds=2)),
            _task("TSK-O-2", "AG-02", "completed_with_gaps", T, T, T + timedelta(seconds=4)),
            _task("TSK-O-3", "AG-02", "failed", T, T, T + timedelta(seconds=6), breached=T),
            _task("TSK-O-4", "AG-04", "completed", T - timedelta(days=1), T, T + timedelta(seconds=10)),
            _task("TSK-O-5", "AG-04", "in_progress", T, T),
            _task("TSK-O-6", "AG-04", "created", T),
            _task("TSK-O-OLD", "AG-02", "failed", T - timedelta(days=40)),  # outside a 7-day window, still not "now"
        ])
        db.add_all([
            _run("TSK-O-1", "AG-02", "1.0000", skill="SKL-SA-02"),
            _run("TSK-O-2", "AG-02", "0.5000", skill="SKL-SA-02", tin=500, tout=50),
            _run("TSK-O-3", "AG-02", "0.2500", status="error", skill="SKL-SA-03"),
            _run("TSK-O-4", "AG-04", "2.0000", model="claude-sonnet-5-5", skill="SKL-PR-02", tin=4000, tout=400,
                 at=T - timedelta(days=1)),
        ])
        db.commit()


def test_operations_overview_agents_cost_basis_and_health(login):
    _seed_ops()
    r = login(OP).get("/api/v1/usage/operations?days=7")
    assert r.status_code == 200, r.text
    o = r.json()
    ov = o["overview"]
    assert (ov["executions"], ov["completed"], ov["completed_with_gaps"], ov["failed"]) == (6, 3, 1, 1)
    assert ov["success_rate_pct"] == "75.00"  # 3 done / (3 done + 1 failed)
    assert ov["avg_duration_ms"] == 5500  # (2 + 4 + 6 + 10) s / 4 finished
    assert (ov["running_now"], ov["pending_now"]) == (1, 1)
    assert ov["sla_breaches"] == {"tasks": 1, "workflows": 0, "approvals": 0}
    ag = {a["agent_id"]: a for a in o["agents"]}
    assert list(ag) == ["AG-02", "AG-04"]
    s, p = ag["AG-02"], ag["AG-04"]
    assert (s["executions"], s["completed"], s["failed"], s["success_rate_pct"]) == (3, 2, 1, "66.67")
    assert (s["llm_calls"], s["llm_failed"], s["input_tokens"], s["output_tokens"], s["tokens"]) == (3, 1, 2500, 250, 2750)
    assert s["cost"] == "1.7500" and s["avg_cost_per_execution"] == "0.5833" and s["avg_duration_ms"] == 4000
    assert (p["executions"], p["llm_calls"], p["cost"], p["avg_cost_per_execution"]) == (3, 1, "2.0000", "0.6667")
    assert p["success_rate_pct"] == "100.00"
    cost = o["cost"]
    assert cost["estimated"]["today"] == "1.7500" and "not an invoice" in cost["estimated"]["basis"]
    assert cost["provider_reported"]["available"] is False and cost["provider_reported"]["reason"]
    assert cost["budget"]["daily_inr"] == "2000.0000" and cost["budget"]["used_today_pct"] == "0.09"
    health = {h["key"]: h for h in o["health"]}
    assert set(health) == {"api", "database", "workers", "scheduler", "gateway", "outlook"}
    assert health["api"]["status"] == "ok" and health["database"]["status"] == "ok"
    assert health["gateway"]["status"] == "not_used" and "LLM_MODE=mock" in health["gateway"]["detail"]
    assert health["outlook"]["status"] == "not_used"


def test_operations_with_no_activity_reports_unavailable_rates_not_zero(login):
    with SessionLocal() as db:
        db.query(AgentRun).delete()
        db.query(Task).delete()
        db.commit()
    o = login(OP).get("/api/v1/usage/operations?days=1").json()
    assert o["overview"]["executions"] == 0 and o["overview"]["success_rate_pct"] is None
    assert o["overview"]["avg_duration_ms"] is None
    assert all(a["avg_cost_per_execution"] is None and a["success_rate_pct"] is None for a in o["agents"])


def test_summary_adds_skill_month_and_per_task_figures(login):
    _seed_ops()
    s = login(OP).get("/api/v1/usage/summary?days=7").json()
    assert s["cost_kind"] == "estimated"
    t = s["totals"]
    assert t["cost"] == "3.7500" and t["tasks"] == 4 and t["avg_cost_per_task"] == "0.9375"
    assert t["cost_month_to_date"] == "3.7500"
    skills = {x["key"]: x["cost"] for x in s["by_skill"]}
    assert skills == {"SKL-PR-02": "2.0000", "SKL-SA-02": "1.5000", "SKL-SA-03": "0.2500"}
    assert s["by_month"] == [{"month": "2026-12", "calls": 4, "input_tokens": 6500, "output_tokens": 650, "cost": "3.7500"}]


def test_run_log_filters_by_model_and_date_range(login):
    _seed_ops()
    op = login(OP)
    r = op.get("/api/v1/usage/runs?model=claude-sonnet-5-5").json()
    assert r["total"] == 1 and r["items"][0]["task_id"] == "TSK-O-4"
    assert r["items"][0]["skills"] == ["SKL-PR-02"] and r["items"][0]["tokens"] == 4400
    day = op.get("/api/v1/usage/runs?date_from=2026-12-06&date_to=2026-12-06").json()
    assert [i["task_id"] for i in day["items"]] == ["TSK-O-4"]
    assert op.get("/api/v1/usage/runs?date_from=2026-12-07").json()["total"] == 3
    assert op.get("/api/v1/usage/runs?date_from=2026-12-07&date_to=2026-12-01").status_code == 422
    assert op.get("/api/v1/usage/runs?date_from=2026-01-01&date_to=2026-12-07").status_code == 422


@pytest.mark.parametrize("email", [SE, "purchase.exec@company.example", "finance@company.example", "stores@company.example"])
def test_operations_and_cost_is_refused_without_agents_read(login, email):
    s = login(email)
    for url in ("/api/v1/usage/operations", "/api/v1/usage/summary", "/api/v1/usage/runs", "/api/v1/llm/gateway", "/api/v1/llm/stats"):
        assert s.get(url).status_code == 403, url


def test_operations_never_returns_gateway_keys(login, monkeypatch):
    from app.core.config import get_settings

    secret = "sk-test-operations-not-for-the-browser"
    monkeypatch.setattr(get_settings(), "litellm_sales_api_key", SecretStr(secret))
    adm = login(ADMIN)
    for url in ("/api/v1/usage/operations", "/api/v1/llm/gateway", "/api/v1/llm/stats?minutes=129600", "/api/v1/usage/summary"):
        r = adm.get(url)
        assert r.status_code == 200, url
        assert secret not in r.text and "api_key" not in r.text, url


# ------------------------------------------------------------------ platform_admin visibility (ADR-022)
def _quotation_and_approval(login):
    send_mail(login(SE), "sales", "priya.raman@kaverimotion.example", ENQUIRY_SUBJECT, ENQUIRY_BODY)
    sh = login(SH)
    enq = sh.get("/api/v1/sales/enquiries").json()["items"][0]
    q = sh.get(f"/api/v1/sales/quotations/{sh.get(f'/api/v1/sales/enquiries/{enq['id']}').json()['quotation']['id']}").json()
    with SessionLocal() as db:
        apr = db.execute(select(Approval).where(Approval.status == "pending")).scalars().first()
    return enq, q, apr


def test_admin_reads_every_business_module(login):
    enq, q, apr = _quotation_and_approval(login)
    adm = login(ADMIN)
    for url in ("/api/v1/sales/enquiries", f"/api/v1/sales/enquiries/{enq['id']}", "/api/v1/sales/quotations",
                f"/api/v1/sales/quotations/{q['id']}", "/api/v1/sales/customers", "/api/v1/sales/opportunities",
                "/api/v1/sales/followups", "/api/v1/sales/summary", "/api/v1/procurement/requisitions",
                "/api/v1/procurement/shortages", "/api/v1/procurement/rfqs", "/api/v1/procurement/suppliers",
                "/api/v1/procurement/purchase-orders", "/api/v1/procurement/summary", "/api/v1/approvals?status=all",
                f"/api/v1/approvals/{apr.id}", "/api/v1/agents", "/api/v1/audit", "/api/v1/policies", "/api/v1/usage/operations"):
        assert adm.get(url).status_code == 200, url
    # all rows, like the other read-everything roles: the admin sees the sales executive's enquiry
    assert any(e["id"] == enq["id"] for e in adm.get("/api/v1/sales/enquiries").json()["items"])


def test_admin_gets_read_only_business_access(login):
    enq, q, apr = _quotation_and_approval(login)
    adm = login(ADMIN)
    # restricted financial fields stay hidden
    assert "internal" not in adm.get(f"/api/v1/sales/quotations/{q['id']}").json()
    pkg = adm.get(f"/api/v1/approvals/{apr.id}").json()
    assert pkg["actionable"] is False
    assert not {"cost_total", "margin_pct", "min_margin_pct"} & set(pkg["package"].get("3_amounts", {}))
    # no transaction authority
    hdr = {"If-Match": str(q["row_version"])}
    assert adm.patch(f"/api/v1/sales/quotations/{q['id']}", json={"notes": "x"}, headers=hdr).status_code == 403
    assert adm.post(f"/api/v1/sales/quotations/{q['id']}/submit").status_code == 403
    assert adm.post(f"/api/v1/approvals/{apr.id}/decision",
                    json={"decision": "approve", "artifact_hash": apr.artifact_hash}).status_code == 403
    assert adm.post("/api/v1/procurement/comparisons/CMP-X/selection", json={"quotation_id": "SQ-X", "reason": "x"}).status_code == 403
    assert adm.post("/api/v1/procurement/purchase-orders/PO-X/grn", json={}).status_code == 403
    assert adm.post("/api/v1/sales/followups/FUP-X/send", json={}).status_code == 403
    assert adm.post("/api/v1/procurement/supplier-followups/SFU-X/send", json={}).status_code == 403
    assert adm.post("/api/v1/sales/customers/CUST-0042/credit-override", json={"reason": "x"}).status_code == 403
    with SessionLocal() as db:
        assert db.get(Approval, apr.id).status == "pending"


def test_admin_cannot_change_financial_policies_or_see_the_margin_floor(login):
    adm, fin, aud = login(ADMIN), login("finance@company.example"), login(AUDITOR)
    r = adm.put("/api/v1/policies/approval_bands", json={"value": {"B1_max": "1", "B2_max": "2"}, "reason": "x", "sign_off_ref": "y"},
                headers={"If-Match": "1"})
    assert r.status_code == 403
    quotation = adm.get("/api/v1/policies").json()["quotation"]
    assert quotation["masked"] is True and quotation["value"]["min_margin_pct"] is None and quotation["can_edit"] is False
    assert all(h["value"]["min_margin_pct"] is None for h in adm.get("/api/v1/policies/quotation/versions").json()["items"])
    # Finance changes the floor; the audit entry carries old and new values. The admin's audit view masks the floor.
    cur = fin.get("/api/v1/policies").json()
    val = {**cur["quotation"]["value"], "min_margin_pct": "19"}
    r = fin.put("/api/v1/policies/quotation", json={"value": val, "reason": "review", "sign_off_ref": "FIN-1"},
                headers={"If-Match": str(cur["quotation"]["row_version"])})
    assert r.status_code == 200, r.text
    entry = next(i for i in adm.get("/api/v1/audit?entity_id=quotation").json()["items"] if i["action"] == "policy.update")
    assert entry["masked"] is True and entry["details"]["new"]["min_margin_pct"] is None
    assert entry["details"]["old"]["min_margin_pct"] is None
    hist = adm.get("/api/v1/audit/quotation/history").json()["items"]
    assert all((h.get("details") or {}).get("new", {}).get("min_margin_pct") is None for h in hist)
    seen = next(i for i in aud.get("/api/v1/audit?entity_id=quotation").json()["items"] if i["action"] == "policy.update")
    assert seen["details"]["new"]["min_margin_pct"] == "19"
    assert adm.get("/api/v1/audit/verify").json()["intact"] is True  # masking is a view; the chain is untouched
