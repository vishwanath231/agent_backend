"""order.confirmed -> demand confirmed (OQ-12, PR-FR-01). Regression for review finding M-04: the handler used the PR
variable of a previous loop, so it crashed when no PR matched and linked the wrong PR when several did."""
from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import select

from app.agents import subscriptions
from app.db import SessionLocal
from app.models.master import Item, MaterialShortage
from app.models.platform import AuditLog, Event, Notification
from app.models.procurement import ProcurementRequirement, PurchaseRequisition
from app.platform import events


def _item(db) -> str:
    return db.execute(select(Item.id).order_by(Item.id)).scalars().first()


def _shortage(db, sid: str, ref: str, status: str = "provisional") -> MaterialShortage:
    s = MaterialShortage(id=sid, item_id=_item(db), plant="P1", required_qty=Decimal("100"), available_qty=Decimal("0"),
                         shortage_qty=Decimal("100"), uom="kg", demand_ref=ref, demand_status=status, dedupe_key=f"t|{sid}")
    db.add(s)
    return s


def _pr(db, pid: str, ref: str, status: str = "provisional") -> PurchaseRequisition:
    pr = PurchaseRequisition(id=pid, source="manual", demand_ref=ref, demand_status=status, dedupe_key=f"t|{pid}")
    db.add(pr)
    return pr


def _req(db, rid: str, ref: str, pr_id: str | None) -> ProcurementRequirement:
    r = ProcurementRequirement(id=rid, item_id=_item(db), demand_ref=ref, dedupe_key=f"t|{rid}", pr_id=pr_id,
                               status="converted" if pr_id else "open")
    db.add(r)
    return r


def _confirm(ref: str | None, so: str = "SO-T-1") -> int:
    with SessionLocal() as db:
        events.publish(db, "order.confirmed", "AG-02", dedupe_key=f"{ref}|{so}", data={"enquiry_id": ref, "sales_order": so})
        db.commit()
    return events.dispatch_pending(SessionLocal)


def _notes(db) -> list[Notification]:
    return list(db.execute(select(Notification).where(Notification.kind == "demand_confirmed").order_by(Notification.id)).scalars())


def test_no_matching_pr_does_not_fail(fresh_db):
    with SessionLocal() as db:
        _shortage(db, "SHT-T-1", "ENQ-T-1")
        _req(db, "REQ-T-1", "ENQ-T-1", None)
        db.commit()
    assert _confirm("ENQ-T-1") == 1
    with SessionLocal() as db:
        assert db.get(MaterialShortage, "SHT-T-1").demand_status == "confirmed"
        assert db.get(ProcurementRequirement, "REQ-T-1").demand_type == "confirmed"
        assert _notes(db) == []
        ev = db.execute(select(Event).where(Event.event_type == "order.confirmed")).scalar_one()
        assert ev.dispatched and not ev.dead_letter and ev.dispatch_attempts == 0


def test_one_pr_is_confirmed_and_linked(fresh_db):
    with SessionLocal() as db:
        _pr(db, "PR-T-1", "ENQ-T-2")
        _req(db, "REQ-T-2", "ENQ-T-2", "PR-T-1")
        db.commit()
    _confirm("ENQ-T-2", "SO-9")
    with SessionLocal() as db:
        assert db.get(PurchaseRequisition, "PR-T-1").demand_status == "confirmed"
        notes = _notes(db)
        assert [(n.link, n.title) for n in notes] == [("/procurement/requisitions/PR-T-1", "PR-T-1: demand confirmed by SO-9")]


def test_multiple_prs_each_get_their_own_link_and_other_orders_are_untouched(fresh_db):
    with SessionLocal() as db:
        _pr(db, "PR-T-A", "ENQ-T-3")
        _pr(db, "PR-T-B", "ENQ-T-3")
        _pr(db, "PR-T-OTHER", "ENQ-T-9")  # another customer's order
        _req(db, "REQ-T-A", "ENQ-T-3", "PR-T-A")
        _req(db, "REQ-T-B", "ENQ-T-3", "PR-T-B")
        db.commit()
    _confirm("ENQ-T-3")
    with SessionLocal() as db:
        links = sorted(n.link for n in _notes(db))
        assert links == ["/procurement/requisitions/PR-T-A", "/procurement/requisitions/PR-T-B"]
        assert db.get(PurchaseRequisition, "PR-T-OTHER").demand_status == "provisional"
        rec = db.execute(select(AuditLog).where(AuditLog.action == "demand.confirmed")).scalar_one()
        assert sorted(rec.details["prs"]) == ["PR-T-A", "PR-T-B"]


def test_cancelled_demand_stays_cancelled(fresh_db):
    with SessionLocal() as db:
        _pr(db, "PR-T-C", "ENQ-T-4", status="cancelled")
        db.commit()
    _confirm("ENQ-T-4")
    with SessionLocal() as db:
        assert db.get(PurchaseRequisition, "PR-T-C").demand_status == "cancelled"
        assert _notes(db) == []


def test_duplicate_confirmation_and_redelivery_are_idempotent(fresh_db):
    with SessionLocal() as db:
        _pr(db, "PR-T-D", "ENQ-T-5")
        db.commit()
    _confirm("ENQ-T-5")
    assert _confirm("ENQ-T-5") == 0  # same order confirmed twice: the outbox suppresses the duplicate event
    # Redelivery of the same event (e.g. a worker crashed after the handler ran): handler runs again, nothing changes.
    with SessionLocal() as db:
        ev = db.execute(select(Event).where(Event.event_type == "order.confirmed")).scalar_one()
        subscriptions.confirm_demand(db, ev)
        db.commit()
    with SessionLocal() as db:
        assert len(_notes(db)) == 1
        assert len(db.execute(select(AuditLog).where(AuditLog.action == "demand.confirmed")).scalars().all()) == 1


def test_failure_rolls_back_every_change_and_retries(fresh_db, monkeypatch):
    with SessionLocal() as db:
        _shortage(db, "SHT-T-6", "ENQ-T-6")
        _pr(db, "PR-T-6", "ENQ-T-6")
        db.commit()

    def boom(*a, **k):
        raise RuntimeError("workflow store unavailable")

    monkeypatch.setattr(subscriptions.workflow, "signal", boom)
    assert _confirm("ENQ-T-6") == 0
    with SessionLocal() as db:
        assert db.get(PurchaseRequisition, "PR-T-6").demand_status == "provisional"
        assert db.get(MaterialShortage, "SHT-T-6").demand_status == "provisional"
        assert _notes(db) == []
        ev = db.execute(select(Event).where(Event.event_type == "order.confirmed")).scalar_one()
        assert not ev.dispatched and ev.dispatch_attempts == 1 and "unavailable" in ev.last_error
        ev.next_attempt_at = None
        db.commit()
    monkeypatch.undo()
    assert events.dispatch_pending(SessionLocal) == 1
    with SessionLocal() as db:
        assert db.get(PurchaseRequisition, "PR-T-6").demand_status == "confirmed"
        assert len(_notes(db)) == 1


@pytest.mark.parametrize("data", [{}, {"enquiry_id": None}])
def test_event_without_enquiry_changes_nothing(fresh_db, data):
    with SessionLocal() as db:
        _pr(db, "PR-T-7", "ENQ-T-7")
        events.publish(db, "order.confirmed", "AG-02", dedupe_key=f"x|{len(data)}", data=data)
        db.commit()
    assert events.dispatch_pending(SessionLocal) == 1
    with SessionLocal() as db:
        assert db.get(PurchaseRequisition, "PR-T-7").demand_status == "provisional"
