"""Pydantic schemas: input validation and server-side masking of cost/margin, built from real ORM rows."""
from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.db import SessionLocal
from app.schemas import (
    ApprovalDecisionIn, ApprovalRead, CustomerDetail, ItemRead, PurchaseRequisitionCreate, QuotationDetail, QuotationUpdate,
    RequirementRead,
)
from tests.test_failure_paths import _enquiry
from tests.test_xwf01_scenario import SE, SH


def test_input_schemas_reject_unsafe_values():
    ok = PurchaseRequisitionCreate(item_id="ALU-6063-BILLET", qty="68.5", uom="kg", need_by="2026-12-18", reason="shortage")
    assert ok.qty == Decimal("68.5")
    for bad in ({"qty": "-1"}, {"qty": "0"}, {"qty": "1.23456"}, {"reason": ""}, {"id": "PR-2026-0001"}):
        with pytest.raises(ValidationError):
            PurchaseRequisitionCreate(**{"item_id": "X", "qty": "1", "uom": "kg", "need_by": "2026-12-18", "reason": "abc", **bad})
    with pytest.raises(ValidationError):  # totals are computed by code, never accepted from a client
        QuotationUpdate(grand_total="1.00")
    with pytest.raises(ValidationError):
        QuotationUpdate(lines=[{"line_no": 1, "unit_price": "12.123456"}])
    with pytest.raises(ValidationError):
        ApprovalDecisionIn(decision="approve", artifact_hash="not-a-hash")
    with pytest.raises(ValidationError):
        ApprovalDecisionIn(decision="auto_approve", artifact_hash="a" * 64)


def test_read_schemas_from_orm_and_cost_masking(login):
    from app.agents.sales import service
    from app.models.master import Item
    from app.models.platform import Approval
    from app.models.procurement import ProcurementRequirement
    from app.models.sales import Customer, Quotation

    se, sh = login(SE), login(SH)
    enq = _enquiry(se)
    with SessionLocal() as db:
        q = db.get(Quotation, enq["quotation"]["id"])
        lines = service.lines_of(db, q.id)
        hidden = QuotationDetail.for_user(q, lines, can_view_cost=False).model_dump(mode="json")
        shown = QuotationDetail.for_user(q, lines, can_view_cost=True).model_dump(mode="json")
        assert hidden["internal"] is None and shown["internal"]["margin_pct"] == "21.99"
        assert hidden["grand_total"] == "311520.00" and isinstance(hidden["lines"][0]["unit_price"], str)  # exact decimals
        assert ApprovalRead.model_validate(db.get(Approval, q.approval_id)).snapshot_id is not None
        assert ItemRead.model_validate(db.get(Item, "ALU-HSG-120")).data_mode == "simulated"
        assert CustomerDetail.model_validate(db.get(Customer, "CUST-0042")).gstin == "33AABCK1234F1Z5"
        req = db.execute(select(ProcurementRequirement)).scalars().one()
        assert RequirementRead.model_validate(req).status == "converted"

    # the same masking on the API: the approval snapshot
    apr = q.approval_id
    full = sh.get(f"/api/v1/approvals/{apr}/snapshot").json()
    masked = se.get(f"/api/v1/approvals/{apr}/snapshot").json()
    assert "internal_price_basis" in full["payload"] and full["masked"] is False
    assert "internal_price_basis" not in masked["payload"] and masked["masked"] is True
    assert masked["content_hash"] == full["content_hash"] == sh.get(f"/api/v1/approvals/{apr}").json()["artifact_hash"]
