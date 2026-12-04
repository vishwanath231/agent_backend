"""Stage 2 dashboard aggregation (review M-10, P-05 D-SAL / D-PRC): tile figures come from SQL aggregates, so they stay
right above the list caps (50/100/200 rows). Seeds well over 100 rows per metric and compares the API with independent
counts; checks row scoping, RBAC, Decimal totals, zero versus unavailable, and as_of."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal

from app.core.timeutil import IST, now
from app.db import SessionLocal
from app.models.master import MaterialShortage
from app.models.procurement import PurchaseRequisition
from app.models.sales import Enquiry, Followup, Opportunity, Quotation
from tests.test_xwf01_scenario import PE, PM, SE, SH

SE2 = "sales.exec2@company.example"
STORES = "stores@company.example"
OWNERS = ["USR-SE-03", "USR-SE-04", None]  # exec 1, exec 2, unassigned


def _seed_sales(n=330):
    """n enquiries spread over three owners; every 3rd needs info; today's vs yesterday's; quotations and
    opportunities with paise-precision values; follow-ups due and not due."""
    expect = {o: {"enq_today": 0, "needs_info": 0, "awaiting_approval": 0, "awaiting_customer": 0, "fup_due": 0,
                  "open_opp": 0, "value": Decimal("0")} for o in OWNERS}
    today = datetime(2026, 12, 7, 10, 0, tzinfo=IST)
    with SessionLocal() as db:
        for i in range(n):
            owner = OWNERS[i % 3]
            e = expect[owner]
            created = today if i % 2 == 0 else today - timedelta(days=1)
            status = "needs_info" if i % 3 == 0 else "quoted"
            db.add(Enquiry(id=f"ENQ-V-{i:05d}", status=status, owner_user_id=owner, created_at=created, created_by="test"))
            e["enq_today"] += created == today
            e["needs_info"] += status == "needs_info"
            qs = ["pending_approval", "sent", "draft"][i % 3 if i % 5 else 2]
            db.flush()
            db.add(Quotation(id=f"QUO-V-{i:05d}", enquiry_id=f"ENQ-V-{i:05d}", status=qs, salesperson_id=owner,
                             subtotal=Decimal("1000.01") * (i + 1), tax_total=Decimal("0"), grand_total=Decimal("1000.01") * (i + 1),
                             created_by="test"))
            e["awaiting_approval"] += qs == "pending_approval"
            e["awaiting_customer"] += qs == "sent"
            stage = ["new", "quoted", "won", "lost", "negotiation"][i % 5]
            val = Decimal("12345.67") + Decimal(i) / 100
            db.add(Opportunity(id=f"OPP-V-{i:05d}", enquiry_id=f"ENQ-V-{i:05d}", stage=stage, value=val, owner_user_id=owner,
                               lost_reason="price" if stage == "lost" else None, created_by="test"))
            if stage not in {"won", "lost"}:
                e["open_opp"] += 1
                e["value"] += val
            db.flush()
            due = date(2026, 12, 7) - timedelta(days=i % 4 - 1)  # some due tomorrow (not counted)
            fs = "drafted" if i % 2 else "scheduled"
            db.add(Followup(id=f"FUP-V-{i:05d}", quotation_id=f"QUO-V-{i:05d}", quotation_version=1, due_date=due, kind="T+3",
                            status=fs, owner_user_id=owner, created_by="test"))
            e["fup_due"] += due <= date(2026, 12, 7)
        db.commit()
    return expect


def _sum(expect, owners):
    return {k: sum(expect[o][k] for o in owners) for k in expect[None]}


def test_sales_summary_counts_every_row_and_scopes_like_the_lists(login):
    expect = _seed_sales()
    sh, se, se2 = login(SH), login(SE), login(SE2)
    for s, owners, scope in ((sh, OWNERS, "all"), (se, ["USR-SE-03", None], "own"), (se2, ["USR-SE-04", None], "own")):
        body = s.get("/api/v1/sales/summary").json()
        m, want = body["metrics"], _sum(expect, owners)
        assert body["scope"] == scope and body["unavailable"] == {}
        assert m["enquiries_today"] == want["enq_today"] and m["needs_info"] == want["needs_info"]
        assert m["awaiting_approval"] == want["awaiting_approval"] and m["awaiting_customer"] == want["awaiting_customer"]
        assert m["followups_due"] == want["fup_due"] and m["open_opportunities"] == want["open_opp"]
        assert Decimal(m["pipeline_value_open"]) == want["value"]  # exact Decimal, no float rounding
        assert m["enquiries_sla_overdue"] == 0 and m["approvals_sla_overdue"] == 0
        assert datetime.fromisoformat(body["as_of"]) == now()
    # the head sees more than any capped list would show
    assert sh.get("/api/v1/sales/summary").json()["metrics"]["needs_info"] > 100
    assert login(PE).get("/api/v1/sales/summary").status_code == 403


def test_empty_database_reports_zero_not_unknown(login):
    m = login(SH).get("/api/v1/sales/summary").json()["metrics"]
    assert m["enquiries_today"] == 0 and m["pipeline_value_open"] == "0" and m["approvals_sla_overdue"] == 0
    p = login(PM).get("/api/v1/procurement/summary").json()
    assert p["metrics"]["open_shortages"] == 0 and p["metrics"]["open_po_value"] == "0"
    # no approval SLA is configured for procurement actions: unavailable, not zero
    assert p["metrics"]["approvals_sla_overdue"] is None and "A-S2-SLA-2" in p["unavailable"]["approvals_sla_overdue"]
    assert p["metrics"]["approvals_pending"] == 0


def test_procurement_summary_counts_every_row_and_hides_what_the_role_cannot_see(login):
    with SessionLocal() as db:
        for i in range(160):
            db.add(MaterialShortage(id=f"SHT-V-{i:04d}", item_id="ALU-6063-BILLET", plant="P1", required_qty=Decimal("10"),
                                    available_qty=Decimal("1"), shortage_qty=Decimal("9"), uom="kg",
                                    status="open" if i % 4 else "closed", dedupe_key=f"v|{i}", created_by="test"))
        db.flush()
        for i in range(0, 160, 2):  # PR for every second shortage; a quarter of the PRs closed
            db.add(PurchaseRequisition(id=f"PR-V-{i:04d}", shortage_id=f"SHT-V-{i:04d}", status="closed" if i % 8 == 0 else "draft",
                                       created_by="test"))
        db.commit()
    open_ = [i for i in range(160) if i % 4]
    without_pr = [i for i in open_ if i % 2]
    open_prs = [i for i in range(0, 160, 2) if i % 8]
    pm = login(PM).get("/api/v1/procurement/summary").json()
    assert pm["metrics"]["open_shortages"] == len(open_) == 120
    assert pm["metrics"]["shortages_without_pr"] == len(without_pr)
    assert pm["metrics"]["open_prs"] == len(open_prs)
    st = login(STORES).get("/api/v1/procurement/summary").json()  # stores: procurement.read, no approvals.read
    assert st["metrics"]["open_shortages"] == 120
    assert st["metrics"]["approvals_pending"] is None and st["unavailable"]["approvals_pending"] == "requires approvals.read"
    assert login(SE).get("/api/v1/procurement/summary").status_code == 403


def test_procurement_totals_match_the_open_po_report(login):
    """Chapter 13 scenario up to an open PO: the Decimal total equals the per-PO figures of the pending report."""
    from tests.test_xwf01_scenario import test_chapter13_end_to_end

    test_chapter13_end_to_end(login)
    pe = login(PE)
    rep = pe.get("/api/v1/procurement/reports/pending").json()
    want = sum((Decimal(p["grand_total"]) for p in rep["pos_open"]), Decimal("0"))
    got = pe.get("/api/v1/procurement/summary").json()["metrics"]
    assert Decimal(got["open_po_value"]) == want
    assert got["rfq_replies_outstanding"] == len(rep["rfqs_awaiting"])
