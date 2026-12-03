"""Constraint enforcement in PostgreSQL (the last line of defence behind the application's own validation)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import exc as sa_exc
from sqlalchemy import select, text

from app.db import SessionLocal, engine


def _fails(sql: str, match: str, **kw) -> None:
    with pytest.raises(sa_exc.IntegrityError, match=match), engine().begin() as c:
        c.execute(text(sql), kw)


@pytest.mark.parametrize("sql,constraint", [
    ("UPDATE master_data.stock_balances SET on_hand = -1 WHERE item_id = 'ALU-HSG-120'", "ck_stock_balances_qty_non_negative"),
    ("UPDATE master_data.price_list SET currency = 'inr'", "ck_price_list_currency_iso"),
    ("UPDATE master_data.items SET item_type = 'XX' WHERE id = 'ALU-HSG-120'", "ck_items_item_type"),
    ("UPDATE master_data.items SET data_mode = 'real' WHERE id = 'ALU-HSG-120'", "ck_items_data_mode"),
    ("UPDATE master_data.customers SET gstin = 'NOT-A-GSTIN' WHERE id = 'CUST-0042'", "ck_customers_gstin_format"),
    ("UPDATE master_data.suppliers SET advance_pct = 150 WHERE id = 'SUP-044'", "ck_suppliers_advance_pct_range"),
    ("UPDATE master_data.bom_lines SET usage_per_unit = 0", "ck_bom_lines_usage_positive"),
    ("UPDATE master_data.fx_rates SET rate_to_inr = 0", "ck_fx_rates_rate_positive"),
    ("INSERT INTO master_data.stock_balances (item_id, plant, on_hand, reserved, blocked, rejected, source_system, as_of, "
     "data_mode, created_at, updated_at, row_version) VALUES ('NO-SUCH-ITEM', 'P1', 1, 0, 0, 0, 'fixture', now(), 'simulated', "
     "now(), now(), 1)", "fk_stock_balances_item_id"),
    ("INSERT INTO master_data.stock_balances (item_id, plant, on_hand, reserved, blocked, rejected, source_system, as_of, "
     "data_mode, created_at, updated_at, row_version) VALUES ('ALU-HSG-120', 'P1', 1, 0, 0, 0, 'fixture', now(), 'simulated', "
     "now(), now(), 1)", "uq_stock_balances_item_id_plant"),
])
def test_master_data_constraints(fresh_db, sql, constraint):
    _fails(sql, constraint)


def _quotation(db, **over):
    from app.models.sales import Enquiry, Quotation

    db.add(Enquiry(id="ENQ-2026-9000", created_by="t"))
    db.flush()
    q = Quotation(id="QUO-2026-9001", enquiry_id="ENQ-2026-9000", customer_id="CUST-0042", status="draft", version=1, subtotal=Decimal("100.00"),
                  tax_total=Decimal("18.00"), grand_total=Decimal("118.00"), salesperson_id="USR-SE-03", created_by="test")
    for k, v in over.items():
        setattr(q, k, v)
    db.add(q)
    db.flush()
    return q


@pytest.mark.parametrize("over,constraint", [
    ({"grand_total": Decimal("119.00")}, "ck_quotations_totals_foot"),
    ({"subtotal": Decimal("100.005"), "grand_total": Decimal("118.005")}, "ck_quotations_totals_scale"),
    ({"version": 0}, "ck_quotations_version_positive"),
    ({"customer_id": "CUST-9999"}, "fk_quotations_customer_id"),
    ({"currency": "inr"}, "ck_quotations_currency_iso"),
])
def test_quotation_financial_integrity(fresh_db, over, constraint):
    with SessionLocal() as db, pytest.raises(sa_exc.IntegrityError, match=constraint):
        _quotation(db, **over)


def test_valid_quotation_is_accepted(fresh_db):
    with SessionLocal() as db:
        assert _quotation(db).grand_total == Decimal("118.00")
        db.rollback()


def test_approval_constraints(fresh_db):
    from app.models.platform import Approval

    base = dict(id="APR-2026-9001", action="AP-QUO-SEND", status="pending", band="B1", amount=Decimal("10.00"),
                artifact_type="quotation", artifact_id="QUO-X", artifact_version=1, artifact_hash="a" * 64, package={},
                required_roles=[["sales_head"]], stage=0, requested_by="USR-SE-03", created_by="USR-SE-03")
    for over, constraint in [({"status": "auto_approved"}, "ck_approvals_status"), ({"action": "AP-ANYTHING"}, "ck_approvals_action"),
                             ({"artifact_hash": "abc"}, "ck_approvals_hash_length"), ({"amount": Decimal("-1")}, "ck_approvals_amount_non_negative"),
                             ({"band": "B9"}, "ck_approvals_band")]:
        with SessionLocal() as db, pytest.raises(sa_exc.IntegrityError, match=constraint):
            db.add(Approval(**{**base, **over}))
            db.flush()


def test_task_status_is_constrained(fresh_db):
    _fails("INSERT INTO agent_runtime.tasks (id, capability, agent_id, status, priority, input, attempts, max_attempts, "
           "timeout_s, created_at, updated_at, row_version) VALUES ('TSK-X', 'X', 'AG-02', 'done', 5, '{}', 0, 3, 60, now(), "
           "now(), 1)",
           "ck_tasks_status")


def test_open_requirement_dedupe_is_unique_only_while_open(fresh_db):
    from app.models.procurement import ProcurementRequirement

    def req(i, status="open"):
        return ProcurementRequirement(id=f"REQ-2026-90{i}", item_id="ALU-6063-BILLET", plant="P1", qty=Decimal("68"), uom="kg",
                                      need_by=date(2026, 12, 18), dedupe_key="ALU-6063-BILLET|P1|2026-12-18", status=status,
                                      created_by="test")

    with SessionLocal() as db:
        db.add_all([req(1, "converted"), req(2, "cancelled"), req(3)])  # closed duplicates are history, allowed
        db.commit()
        db.add(req(4))
        with pytest.raises(sa_exc.IntegrityError, match="uq_procurement_requirements_dedupe_open"):
            db.flush()


def test_purchase_order_financial_checks_are_installed(fresh_db):
    """A PO row needs a full comparison chain (FKs), so the checks are asserted from the catalogue here; the
    Chapter 13 scenario then inserts a real PO that satisfies them."""
    with engine().connect() as c:
        defs = dict(c.execute(text(
            "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid = 'procurement.purchase_orders'::regclass "
            "AND contype = 'c'")).all())
    assert "grand_total = ((subtotal + freight) + tax_total)" in defs["ck_purchase_orders_totals_foot"]
    assert "scale(grand_total) <= 2" in defs["ck_purchase_orders_totals_scale"]
    assert {"ck_purchase_orders_version_positive", "ck_purchase_orders_currency_iso"} <= set(defs)


def test_mail_enquiry_link_is_unique(fresh_db):
    """One enquiry per source e-mail (16.3.4 source_message_id): a re-processed message cannot create a second one."""
    from app.models.platform import MailMessage
    from app.models.sales import Enquiry

    with SessionLocal() as db:
        db.add(MailMessage(id="MSG-T1", mailbox="sales", direction="in", from_addr="a@b.example", subject="s", body_text="b",
                           provider_message_id="<t1@b.example>"))
        db.flush()
        db.add(Enquiry(id="ENQ-2026-9001", source_message_id="MSG-T1", created_by="t"))
        db.flush()
        db.add(Enquiry(id="ENQ-2026-9002", source_message_id="MSG-T1", created_by="t"))
        with pytest.raises(sa_exc.IntegrityError, match="uq_enquiries_source_message_id"):
            db.flush()


def test_requirement_created_and_converted_on_pr_intake(login):
    """Shortage -> procurement requirement (16.3.18) -> PR; confirming the order confirms the requirement."""
    from app.models.procurement import ProcurementRequirement, PurchaseRequisition
    from tests.test_failure_paths import _enquiry
    from tests.test_xwf01_scenario import SE

    _enquiry(login(SE))
    with SessionLocal() as db:
        reqs = db.execute(select(ProcurementRequirement)).scalars().all()
        assert len(reqs) == 1
        r = reqs[0]
        pr = db.get(PurchaseRequisition, r.pr_id)
        assert (r.status, r.demand_type, r.item_id, r.qty, pr.requirement_id) == ("converted", "provisional", "ALU-6063-BILLET",
                                                                                  Decimal("68"), r.id)
        assert pr.shortage_id == r.shortage_id is not None
