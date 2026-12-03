"""Database structure on real PostgreSQL: schemas, table placement, types, model/migration drift, seeds, privileges."""
from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import exc as sa_exc
from sqlalchemy import inspect, select, text

from app.db import SCHEMAS, TABLE_SCHEMAS, Base, SessionLocal, engine


def _scalars(sql: str, **kw):
    with engine().connect() as c:
        return c.execute(text(sql), kw).scalars().all()


def test_every_table_lives_in_its_logical_schema(fresh_db):
    import app.models  # noqa: F401

    assert set(_scalars("SELECT nspname FROM pg_namespace")) >= set(SCHEMAS)
    insp = inspect(engine())
    for table, schema in TABLE_SCHEMAS.items():
        assert table in insp.get_table_names(schema=schema), f"{schema}.{table} missing"
    assert set(TABLE_SCHEMAS) == {t.name for t in Base.metadata.tables.values()}
    assert _scalars("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'") == ["alembic_version"]


def test_models_and_migrations_do_not_drift(fresh_db):
    """Same comparison as `alembic check`: the revisions produce exactly the mapped schema."""
    from alembic.autogenerate import compare_metadata
    from alembic.runtime.migration import MigrationContext

    import app.models  # noqa: F401

    with engine().connect() as c:
        mc = MigrationContext.configure(c, opts={"include_schemas": True, "compare_type": True,
                                                  "include_name": lambda n, t, p: t != "schema" or n in SCHEMAS})
        assert compare_metadata(mc, Base.metadata) == []


def test_column_types_money_json_time(fresh_db):
    bad = _scalars("SELECT table_schema||'.'||table_name||'.'||column_name FROM information_schema.columns "
                   "WHERE table_schema = ANY(:s) AND data_type IN ('real','double precision','json','money',"
                   "'timestamp without time zone')", s=list(SCHEMAS))
    assert bad == []
    types = dict(zip(*[iter(_scalars(
        "SELECT unnest(ARRAY[c.column_name, c.data_type]) FROM information_schema.columns c "
        "WHERE c.table_schema = 'sales' AND c.table_name = 'quotations' "
        "AND c.column_name IN ('grand_total','internal','created_at') ORDER BY c.column_name"))] * 2))
    assert types == {"created_at": "timestamp with time zone", "grand_total": "numeric", "internal": "jsonb"}


def test_decimal_scale_round_trips_exactly(fresh_db):
    """Unconstrained NUMERIC keeps the written scale, so approval content hashes stay stable after reload."""
    from app.models.master import PriceListEntry

    with SessionLocal() as db:
        p = db.execute(select(PriceListEntry).where(PriceListEntry.item_id == "ALU-HSG-120")).scalar_one()
        p.unit_price = Decimal("531.5000")  # a different value (528.00 == 528.0000 would not be flushed)
        db.commit()
        db.expire_all()
        assert str(db.get(PriceListEntry, p.id).unit_price) == "531.5000"


def test_seeds_are_idempotent_and_labelled_simulated(fresh_db):
    from app.seed import seed_demo, seed_system

    counts = lambda: {s: n for s, n in _rows_per_table().items()}  # noqa: E731
    before = counts()
    with SessionLocal() as db:
        assert seed_system(db) == 0 and seed_demo(db) == 0  # second run inserts nothing
        db.commit()
    assert counts() == before
    assert _scalars("SELECT DISTINCT data_mode FROM master_data.items") == ["simulated"]
    assert _scalars("SELECT DISTINCT source_system FROM master_data.suppliers") == ["fixture"]


def test_demo_seed_refused_in_production(fresh_db, monkeypatch):
    from app.core.config import get_settings
    from app.seed import seed_demo

    monkeypatch.setattr(get_settings(), "app_env", "production")
    with SessionLocal() as db, pytest.raises(RuntimeError, match="refused in production"):
        seed_demo(db)


def _rows_per_table() -> dict[str, int]:
    out = {}
    with engine().connect() as c:
        for t in Base.metadata.sorted_tables:
            out[t.fullname] = c.execute(text(f"SELECT count(*) FROM {t.fullname}")).scalar()
    return out


# ------------------------------------------------------------------ least privilege (runtime role)
def _as_role(role: str, sql: str, **kw):
    """Run one statement as `role` (SET LOCAL ROLE; the test connection is the schema owner and a member)."""
    with engine().connect() as c:
        with c.begin():
            c.execute(text(f"SET LOCAL ROLE {role}"))
            return c.execute(text(sql), kw).fetchall() if sql.lstrip().upper().startswith("SELECT") else c.execute(text(sql), kw)


def _roles_exist() -> bool:
    return set(_scalars("SELECT rolname FROM pg_roles WHERE rolname IN ('agents_app','agents_readonly')")) == {
        "agents_app", "agents_readonly"}


needs_roles = pytest.mark.skipif("not _roles_exist()", reason="agents_app/agents_readonly roles not created on this server")


@needs_roles
@pytest.mark.parametrize("sql,allowed", [
    ("SELECT count(*) FROM audit.audit_log", True),
    ("INSERT INTO audit.audit_log (ts, actor, actor_type, action, details, prev_hash, hash) "
     "VALUES (now(), 'USR-AD-01', 'user', 'test.priv', '{}', repeat('0', 64), repeat('1', 64))", True),
    ("UPDATE audit.audit_log SET action = 'x'", False),
    ("DELETE FROM audit.audit_log", False),
    ("TRUNCATE audit.audit_log", False),
    ("UPDATE governance.artifact_snapshots SET created_by = 'x'", False),
    ("DELETE FROM governance.artifact_snapshots", False),
    ("CREATE TABLE sales.evil (id int)", False),
    ("ALTER TABLE sales.quotations ADD COLUMN evil int", False),
    ("DROP TABLE sales.followups", False),
    ("UPDATE public.alembic_version SET version_num = 'x'", False),
    ("UPDATE master_data.items SET active = active", True),
    ("SELECT count(*) FROM sales.quotations", True),
])
def test_runtime_role_privileges(fresh_db, sql, allowed):
    if allowed:
        _as_role("agents_app", sql)
    else:
        with pytest.raises(sa_exc.ProgrammingError, match="permission denied|must be owner"):
            _as_role("agents_app", sql)


@needs_roles
def test_readonly_role_cannot_write(fresh_db):
    assert _as_role("agents_readonly", "SELECT count(*) FROM master_data.items")[0][0] == 4
    with pytest.raises(sa_exc.ProgrammingError, match="permission denied"):
        _as_role("agents_readonly", "UPDATE master_data.items SET active = false")


def test_audit_log_is_append_only_even_for_the_owner(fresh_db):
    from app.platform import audit

    with SessionLocal() as db:
        audit.record(db, "USR-AD-01", "test.append", "x", "1", {})
        db.commit()
    for sql in ("UPDATE audit.audit_log SET action = 'x'", "DELETE FROM audit.audit_log"):
        with pytest.raises(sa_exc.ProgrammingError, match="append-only"), engine().begin() as c:
            c.execute(text(sql))


def test_every_foreign_key_column_is_indexed(fresh_db):
    """Ch 16.4: every foreign key column is indexed (leading column of some index)."""
    unindexed = _scalars(
        "SELECT n.nspname||'.'||cl.relname||'.'||a.attname FROM pg_constraint k "
        "JOIN pg_class cl ON cl.oid = k.conrelid JOIN pg_namespace n ON n.oid = cl.relnamespace "
        "JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = k.conkey[1] "
        "WHERE k.contype = 'f' AND NOT EXISTS (SELECT 1 FROM pg_index i WHERE i.indrelid = k.conrelid "
        "AND i.indkey[0] = k.conkey[1])")
    assert unindexed == []


def test_audit_chain_verifies_in_any_session_timezone(fresh_db):
    """Regression (found on a PostgreSQL 18 Windows install with TimeZone=Asia/Calcutta): timestamps read back in a
    non-UTC zone must still re-hash to the stored chain."""
    from app.platform import audit

    with SessionLocal() as db:
        audit.record(db, "USR-AD-01", "test.tz", "x", "1", {"a": 1})
        db.commit()
        db.execute(text("SET TIME ZONE 'Asia/Calcutta'"))
        db.expire_all()
        assert db.execute(text("SHOW timezone")).scalar() == "Asia/Calcutta"
        assert audit.verify_chain(db) == (True, None)
        db.rollback()
