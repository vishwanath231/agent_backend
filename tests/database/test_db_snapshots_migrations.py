"""Approved-artifact snapshots, stale approvals, and the Alembic downgrade/upgrade cycle on PostgreSQL."""
from __future__ import annotations

import pytest
from sqlalchemy import exc as sa_exc
from sqlalchemy import select, text

from app.db import SessionLocal, engine
from tests.conftest import drain
from tests.test_failure_paths import _enquiry
from tests.test_xwf01_scenario import SE, SH, decide


def test_approval_request_stores_exact_snapshot_and_revision_keeps_old_one(login):
    from app.models.platform import Approval, ArtifactSnapshot
    from app.platform import approvals

    se, sh = login(SE), login(SH)
    enq = _enquiry(se)
    q = sh.get(f"/api/v1/sales/quotations/{enq['quotation']['id']}").json()
    with SessionLocal() as db:
        a1 = db.get(Approval, q["approval_id"])
        s1 = db.get(ArtifactSnapshot, a1.snapshot_id)
        assert s1.content_hash == a1.artifact_hash == approvals.content_hash(s1.payload)  # payload re-hashes to the approval
        assert s1.payload["customer"]["lines"][0]["unit_price"] == q["lines"][0]["unit_price"]
        assert (s1.artifact_type, s1.artifact_id, s1.artifact_version) == ("quotation", q["id"], 1)

    # revise the live quotation: the working record changes in place, the first snapshot does not
    se.patch(f"/api/v1/sales/quotations/{q['id']}", json={"lines": [{"line_no": 1, "unit_price": "540.00"}]},
             headers={"If-Match": str(q["row_version"])})
    drain()
    q2 = sh.get(f"/api/v1/sales/quotations/{q['id']}").json()
    with SessionLocal() as db:
        assert db.get(Approval, q["approval_id"]).status == "cancelled"  # superseded by the edit
        snaps = db.execute(select(ArtifactSnapshot).where(ArtifactSnapshot.artifact_id == q["id"])
                           .order_by(ArtifactSnapshot.id)).scalars().all()
        assert len(snaps) == 2
        assert snaps[0].payload["customer"]["lines"][0]["unit_price"] == q["lines"][0]["unit_price"]  # what v1 showed
        assert snaps[1].payload["customer"]["lines"][0]["unit_price"] == q2["lines"][0]["unit_price"]
        assert q2["lines"][0]["unit_price"] != q["lines"][0]["unit_price"]
        assert db.get(Approval, q2["approval_id"]).snapshot_id == snaps[1].id
    decide(sh, q2["approval_id"])
    assert sh.get(f"/api/v1/sales/quotations/{q['id']}").json()["status"] == "sent"


def test_approval_cannot_be_requested_for_content_that_is_not_current(fresh_db):
    """approvals.create re-derives the payload: a caller cannot bind an approval to a hash nobody can see."""
    from app.core.errors import Invalid
    from app.models.sales import Enquiry, Quotation
    from app.platform import approvals

    with SessionLocal() as db:
        db.add(Enquiry(id="ENQ-2026-9100", created_by="t"))
        db.flush()
        db.add(Quotation(id="QUO-2026-9100", enquiry_id="ENQ-2026-9100", customer_id="CUST-0042", status="draft", version=1, created_by="t",
                         salesperson_id="USR-SE-03"))
        db.flush()
        pkg = {k: {} for k in approvals.PACKAGE_SECTIONS}
        with pytest.raises(Invalid) as ei:
            approvals.create(db, action="AP-QUO-SEND", artifact_type="quotation", artifact_id="QUO-2026-9100",
                             artifact_version=1, artifact_hash="f" * 64, amount=None, package=pkg, requested_by="USR-SE-03")
        assert ei.value.code == "APPROVAL_STALE"
        db.rollback()


def test_snapshots_are_immutable(login):
    _enquiry(login(SE))
    for sql in ("UPDATE governance.artifact_snapshots SET payload = '{}'", "DELETE FROM governance.artifact_snapshots"):
        with pytest.raises(sa_exc.ProgrammingError, match="append-only"), engine().begin() as c:
            c.execute(text(sql))


def test_migrations_downgrade_to_base_and_upgrade_again(fresh_db):
    """Every revision's downgrade works and the chain rebuilds the same schema (run on the _test database)."""
    from alembic import command

    from app import migrate
    from tests.conftest import TEST_DB_URL, reset_database

    engine().dispose()  # no pooled connection may hold locks on the tables being dropped
    cfg = migrate.config(TEST_DB_URL)
    command.downgrade(cfg, "0007_procurement")  # privileges + triggers off
    with engine().connect() as c:
        assert c.execute(text("SELECT count(*) FROM pg_trigger WHERE tgname = 'trg_audit_log_immutable'")).scalar() == 0
    command.downgrade(cfg, "base")
    with engine().connect() as c:
        left = c.execute(text("SELECT table_schema||'.'||table_name FROM information_schema.tables "
                              "WHERE table_schema NOT IN ('pg_catalog','information_schema')")).scalars().all()
        assert left == ["public.alembic_version"]
        assert c.execute(text("SELECT count(*) FROM pg_namespace WHERE nspname = 'procurement'")).scalar() == 0
    engine().dispose()
    migrate.upgrade("head", TEST_DB_URL)
    with engine().connect() as c:
        assert migrate.current_revision(c) == migrate.head_revision()
    reset_database()  # leave the scenario data for later tests
