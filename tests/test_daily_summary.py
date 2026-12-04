"""Stage 2 Daily Activity Summary (P-02 §10; SA-FR-27, PR-FR-30; review M-05): JOB-08 at 19:00 IST produces one
artifact per agent (AG-02 and the AG-04 evening summary) with exactly the six P-02 §10 sections, idempotently."""
from __future__ import annotations

from sqlalchemy import select

from app.db import SessionLocal
from app.models.platform import Artifact, Notification, Task
from app.platform import daily_summary, scheduler
from tests.conftest import at, drain
from tests.fixtures import ENQUIRY_BODY, ENQUIRY_SUBJECT
from tests.test_xwf01_scenario import PM, SE, SH, send_mail

OP = "operator@company.example"
META = {"id", "agent_id", "sha256", "date", "as_of", "timezone"}


def _run_job():
    scheduler.j_daily_summaries()
    drain()


def test_job08_produces_both_summaries_with_exactly_the_six_sections(login):
    se = login(SE)
    send_mail(se, "sales", "priya.raman@kaverimotion.example", ENQUIRY_SUBJECT, ENQUIRY_BODY)  # 09:30, approval pending
    with SessionLocal() as db:  # one failed AG-04 task today, with a reason
        db.add(Task(id="TSK-T-FAIL", agent_id="AG-04", capability="PRC.EXTRACT_QUOTE", status="failed", input={"rfq_id": "RFQ-X"},
                    error={"code": "PARSE_FAILED", "message": "unreadable"}, finished_at=at_now(), created_by="test"))
        db.commit()
    at(2026, 12, 7, 19, 0)
    _run_job()
    op = login(OP)
    items = op.get("/api/v1/daily-summaries").json()["items"]
    assert sorted(i["agent_id"] for i in items) == ["AG-02", "AG-04"] and {i["date"] for i in items} == {"2026-12-07"}
    by = {i["agent_id"]: op.get(f"/api/v1/daily-summaries/{i['id']}").json() for i in items}
    for s in by.values():
        assert set(s) - META == set(daily_summary.SECTIONS)  # P-02 §10: six sections, no invented ones
    s2 = by["AG-02"]
    assert s2["completed_tasks"]["count"] >= 3 and "ENQ-2026-000418" in s2["completed_tasks"]["key_ids"]
    rec = s2["recommendations"]["items"]
    assert rec and rec[0]["type"] == "approval" and rec[0]["action"] == "AP-QUO-SEND"
    risk = s2["pending_tasks"]["sla_risk"]  # approval requested 09:30, 4 h SLA: overdue at 19:00
    assert risk["overdue_count"] == 1 and risk["overdue"][0]["type"] == "approval"
    ca = s2["critical_alerts"]  # P1/P2 is not invented: unavailable, with breaches and events listed separately
    assert ca["p1_p2"]["count"] is None and "P-01 §5.2" in ca["p1_p2"]["unavailable"]
    assert [b["type"] for b in ca["open_sla_breaches"]["items"]] == ["approval"] and ca["open_sla_breaches"]["count"] == 1
    assert ca["high_severity_events"]["count"] == len(ca["high_severity_events"]["items"])
    perf = s2["performance"]
    assert perf["enquiry_extraction_p95_min"]["target"] == "p95 < 15 min" and perf["enquiry_extraction_p95_min"]["sample"] == 1
    assert perf["unapproved_external_sends"]["value"] == 0
    assert perf["quote_field_error_pct"]["value"] is None and perf["quote_field_error_pct"]["unavailable"]
    s4 = by["AG-04"]
    assert s4["failed_tasks"] == {"count": 1, "reasons": [{"code": "PARSE_FAILED", "count": 1, "task_ids": ["TSK-T-FAIL"]}]}
    assert s4["performance"]["unapproved_po_sends"]["value"] == 0 and "rfq_ageing" in s4["performance"]
    # Business owners are told once; re-running the job changes nothing.
    _run_job()
    with SessionLocal() as db:
        assert len(db.execute(select(Artifact).where(Artifact.kind == "daily_summary")).scalars().all()) == 2
        notes = db.execute(select(Notification).where(Notification.kind == "daily_summary", Notification.dedupe_key.like("dsum|%"))).scalars().all()
        assert sorted(n.role for n in notes) == ["purchase_manager", "sales_head"]


def test_summaries_are_read_only_for_monitoring_roles(login):
    at(2026, 12, 7, 19, 0)
    _run_job()
    assert login(SE).get("/api/v1/daily-summaries").status_code == 403
    for email in (SH, PM, OP):
        assert login(email).get("/api/v1/daily-summaries").status_code == 200


def at_now():
    from app.core.timeutil import now

    return now()
