"""Unit tests for deterministic business logic (TC-UT-*). These never call an LLM."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.agents.procurement.service import credit_days_of, pr_quantity, score_row
from app.core.money import inr, money
from app.core.timeutil import add_business_days
from app.platform.envelope import Conflict, Envelope, fail, ok
from app.platform.grounding import ground_fields, grounded

W = {"price": 30, "delivery": 20, "quality": 20, "spec": 15, "reliability": 10, "payment": 5}


def test_pr_quantity_moq_and_lot():  # PR-BR: qty = roundup_to_lot(max(shortage, MOQ))
    assert pr_quantity(Decimal("68"), Decimal("100"), Decimal("50"))[0] == 100
    assert pr_quantity(Decimal("120"), Decimal("100"), Decimal("50"))[0] == 150
    assert pr_quantity(Decimal("68"), None, None)[0] == 68


def test_rm_requirement_formula():  # TC-UT-02: 200 x 0.80 x 1.05 = 168; 168 - 100 = 68
    rm = Decimal(200) * Decimal("0.80") * (1 + Decimal(5) / 100)
    assert rm == Decimal("168.0000") and rm - 100 == 68


def test_cost_and_margin():  # TC-UT-03
    cost = money(Decimal("0.84") * 285) + Decimal("108.00") + Decimal("42.00") + Decimal("22.50")
    assert cost == Decimal("411.90")
    margin = (Decimal(528) - cost) / Decimal(528) * 100
    assert margin.quantize(Decimal("0.01")) == Decimal("21.99")
    assert money(Decimal(528) * 500) == Decimal("264000.00")
    assert money(Decimal("264000") * Decimal("0.18")) == Decimal("47520.00")


def test_landed_cost_sup011():  # TC-UT-04: (279*100 + 1500)/100 = 294 (GST recoverable, excluded)
    assert (Decimal(279) * 100 + 1500) / 100 == 294


@pytest.mark.parametrize("sup,kw,total", [
    ("SUP-011", dict(landed_unit=Decimal(294), eta=date(2026, 12, 17), incidents=1, spec="Y", otd=Decimal("93.94"),
                     credit_days=30, advance=False), "93.81"),
    ("SUP-019", dict(landed_unit=Decimal(304), eta=date(2026, 12, 22), incidents=3, spec="partial", otd=Decimal("81.00"),
                     credit_days=45, advance=False), "63.73"),
    ("SUP-044", dict(landed_unit=Decimal(285), eta=date(2026, 12, 15), incidents=None, spec="Y", otd=None,
                     credit_days=None, advance=True), "80.00"),
])
def test_scoring(sup, kw, total):  # TC-UT-06 Chapter 13 scores
    r = score_row(W, lowest=Decimal(285), need_by=date(2026, 12, 18), **kw)
    assert str(r["total"]) == total, (sup, r)


def test_scoring_no_history_is_neutral_and_flagged():
    r = score_row(W, landed_unit=Decimal(285), lowest=Decimal(285), eta=None, need_by=date(2026, 12, 18), incidents=None,
                  spec=None, otd=None, credit_days=None, advance=False)
    assert r["criteria"]["quality"] == "50.00" and r["no_history"] == {"quality": True, "reliability": True}
    assert r["criteria"]["delivery"] == "0.00"  # no ETA -> no delivery credit (never invented)


def test_credit_terms():
    assert credit_days_of("30 days credit") == (30, False)
    assert credit_days_of("50% advance, balance before dispatch") == (None, True)
    assert credit_days_of(None) == (None, False)


def test_otd():  # 31 of 33 on time
    assert (Decimal(31) / 33 * 100).quantize(Decimal("0.01")) == Decimal("93.94")


def test_bands(fresh_db):  # TC-UT-08
    from app.db import SessionLocal
    from app.platform.approvals import band_for

    with SessionLocal() as db:
        assert band_for(db, Decimal("25000")) == "B1"
        assert band_for(db, Decimal("25000.01")) == "B2"
        assert band_for(db, Decimal("1000000")) == "B2"
        assert band_for(db, Decimal("1000001")) == "B3"


def test_envelope_never_invent_rules():
    e = ok("AG-02", "X", "s", missing_fields=["qty"])
    assert e.status == "completed_with_gaps"
    e = ok("AG-02", "X", "s", conflicts=[Conflict(field="uom", values=["kg", "pcs"])])
    assert e.status == "completed_with_gaps"
    e = ok("AG-02", "X", "s", confidence=Decimal("0.6"))
    assert e.status == "completed_with_gaps" and e.next_actions[0].action == "human_review"
    assert fail("AG-02", "X", "E", "m").error.code == "E"
    with pytest.raises(ValueError):
        Envelope(agent_id="AG-02", capability="X", status="failed", summary="no error")
    with pytest.raises(ValueError):
        ok("AG-02", "X", "s", confidence=Decimal("1.5"))


def test_number_grounding():  # SVC-22
    src = "Quantity: 500 pcs, budget Rs 480 per piece, total 1,25,000.50"
    assert grounded("500", src) and grounded(480, src) and grounded("125000.5", src)
    assert not grounded("450", src)
    out, dropped = ground_fields({"qty": "500", "price": "450"}, src, ["qty", "price"])
    assert out == {"qty": "500", "price": None} and dropped == ["price"]


def test_inr_grouping():
    assert inr(311520) == "3,11,520.00" and inr(34692) == "34,692.00" and inr(999) == "999.00"
    assert inr(12345678.5) == "1,23,45,678.50"


def test_business_days_mon_sat():
    assert add_business_days(date(2026, 12, 30), -10) == date(2026, 12, 18)
    assert add_business_days(date(2026, 12, 18), 5) == date(2026, 12, 24)  # Sunday 20-Dec skipped


def test_audit_chain_detects_tamper(fresh_db):
    from sqlalchemy import exc as sa_exc
    from sqlalchemy import select, text

    from app.db import SessionLocal
    from app.models.platform import AuditLog
    from app.platform import audit

    with SessionLocal() as db:
        audit.record(db, "USR-AD-01", "test.one", "x", "1", {"a": 1})
        audit.record(db, "USR-AD-01", "test.two", "x", "2", {"b": 2})
        db.commit()
        assert audit.verify_chain(db) == (True, None)
        row = db.execute(select(AuditLog).where(AuditLog.action == "test.one")).scalar_one()
        row.details = {"a": 999}
        with pytest.raises(sa_exc.ProgrammingError, match="append-only"):  # the trigger refuses the edit
            db.commit()
        db.rollback()
        # Tampering that bypasses the trigger (the schema owner disabling it) is still detected by the hash chain.
        db.execute(text("ALTER TABLE audit.audit_log DISABLE TRIGGER trg_audit_log_immutable"))
        db.execute(text("UPDATE audit.audit_log SET details = '{\"a\": 999}' WHERE id = :i"), {"i": row.id})
        db.execute(text("ALTER TABLE audit.audit_log ENABLE TRIGGER trg_audit_log_immutable"))
        db.commit()
        db.expire_all()  # read the stored rows, not the session's copies
        ok_, bad = audit.verify_chain(db)
        assert not ok_ and bad == row.id
