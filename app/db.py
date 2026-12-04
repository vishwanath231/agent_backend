"""Database engine, sessions and declarative base. PostgreSQL only (ADR-013, ADR-014).

* Tables live in logical PostgreSQL schemas (TABLE_SCHEMAS below is the single source of truth); foreign keys
  across schemas are normal FKs inside the one `manufacturing_agents` database.
* Business IDs are text keys from `platform.sequences` (Ch 16.4); timestamps are TIMESTAMPTZ (UTC);
  money and quantities are NUMERIC handled as Python Decimal; flexible payloads are JSONB.
* Sessions are synchronous SQLAlchemy 2 sessions (psycopg 3): one per request or per worker task, never shared.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal

from sqlalchemy import MetaData, Numeric, String, create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.types import TypeDecorator

from app.core.config import get_settings

# --------------------------------------------------------------------------- logical schemas
# Owner / purpose of each schema: docs/database/schema-inventory.md. Every mapped table must be listed here.
SCHEMAS = ("identity", "master_data", "sales", "procurement", "governance", "agent_runtime", "integration", "platform", "audit")
TABLE_SCHEMAS: dict[str, str] = {
    # identity: users and sessions (IdP projection, DP-04)
    "users": "identity", "user_sessions": "identity",
    # master_data: read projections of ERP/CRM masters + AG-03 stub inventory records (Ch 16.2)
    "customers": "master_data", "customer_contacts": "master_data", "items": "master_data", "bom_lines": "master_data",
    "routings": "master_data", "stock_balances": "master_data", "price_list": "master_data", "fx_rates": "master_data",
    "suppliers": "master_data", "supplier_items": "master_data", "purchase_history": "master_data",
    "quality_incidents": "master_data", "material_shortages": "master_data",
    # sales: AG-02 records
    "enquiries": "sales", "enquiry_lines": "sales", "opportunities": "sales", "quotations": "sales",
    "quotation_lines": "sales", "followups": "sales",
    # procurement: AG-04 records
    "procurement_requirements": "procurement", "purchase_requisitions": "procurement", "pr_lines": "procurement",
    "rfqs": "procurement", "rfq_suppliers": "procurement", "supplier_quotations": "procurement",
    "comparisons": "procurement", "comparison_rows": "procurement", "purchase_orders": "procurement",
    "po_lines": "procurement", "po_confirmations": "procurement", "delay_records": "procurement",
    "supplier_performance": "procurement", "supplier_followups": "procurement",
    # governance: approvals, immutable approved-artifact snapshots, versioned policies
    "approvals": "governance", "artifact_snapshots": "governance", "policies": "governance", "policy_versions": "governance",
    # agent_runtime: tasks, workflows, model/tool/skill traces, controls, job leases
    "tasks": "agent_runtime", "workflows": "agent_runtime", "agent_runs": "agent_runtime", "tool_calls": "agent_runtime",
    "agent_controls": "agent_runtime", "skill_controls": "agent_runtime", "skill_executions": "agent_runtime",
    "job_locks": "agent_runtime",
    # integration: mail, threads, outbox events, idempotent external executions, API idempotency keys
    "mail_messages": "integration", "mail_connections": "integration", "conversation_threads": "integration", "events": "integration",
    "executions": "integration", "idempotency_keys": "integration",
    # platform: notifications, document/artifact metadata, business-id sequences
    "notifications": "platform", "artifacts": "platform", "sequences": "platform",
    # audit: append-only hash-chained log (no UPDATE/DELETE for the application role, trigger-protected)
    "audit_log": "audit",
}

# Stable constraint names (Alembic compares and renames reliably; names stay under PostgreSQL's 63 characters).
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s",
    "pk": "pk_%(table_name)s",
}


class DecimalType(TypeDecorator):
    """Exact decimals: unconstrained PostgreSQL NUMERIC, Python Decimal.

    Unconstrained NUMERIC keeps the scale that was written (528.0000 reads back as 528.0000), so values, API output
    and approval content hashes do not change after a reload. Precision rules (2 dp amounts, 4 dp unit prices,
    3 dp quantities) are applied by app.core.money and checked by CHECK constraints on the key financial columns.
    (`impl` stays String(40) only so that revision 0001, which was written with `DecimalType(length=40)`, still loads.)"""

    impl = String(40)
    cache_ok = True

    def load_dialect_impl(self, dialect):
        return dialect.type_descriptor(Numeric(asdecimal=True))

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return value if isinstance(value, Decimal) else Decimal(str(value))

    def process_result_value(self, value, dialect):
        return None if value is None else Decimal(str(value))


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {Decimal: DecimalType, dict: JSONB, list: JSONB}

    def __init_subclass__(cls, **kw):
        """Place every mapped table in its logical schema (TABLE_SCHEMAS) before SQLAlchemy builds the Table."""
        name = cls.__dict__.get("__tablename__")
        if name:
            schema = TABLE_SCHEMAS.get(name)
            if schema is None:
                raise RuntimeError(f"table {name!r} has no schema in app.db.TABLE_SCHEMAS")
            args = cls.__dict__.get("__table_args__")
            if args is None:
                cls.__table_args__ = {"schema": schema}
            elif isinstance(args, dict):
                cls.__table_args__ = {**args, "schema": schema}
            else:  # tuple of constraints, optionally ending with a kwargs dict
                *items, last = args if args else ({},)
                if isinstance(last, dict):
                    cls.__table_args__ = (*items, {**last, "schema": schema})
                else:
                    cls.__table_args__ = (*args, {"schema": schema})
        super().__init_subclass__(**kw)

    def __init__(self, **kwargs):
        """Apply Python-side column defaults at construction, so new objects are usable before flush
        (e.g. `obj.attempts += 1`). Explicit kwargs always win."""
        for col in self.__table__.columns:
            key = col.key
            if key in kwargs or col.default is None:
                continue
            d = col.default
            if d.is_scalar:
                kwargs[key] = d.arg
            elif d.is_callable:
                try:
                    kwargs[key] = d.arg(None)
                except TypeError:
                    continue
        for k, v in kwargs.items():
            if not hasattr(type(self), k):
                raise TypeError(f"{k!r} is an invalid keyword argument for {type(self).__name__}")
            setattr(self, k, v)


def _json_default(o):
    import datetime as _dt
    import enum as _enum

    if isinstance(o, Decimal):
        return str(o)
    if isinstance(o, (_dt.datetime, _dt.date)):
        return o.isoformat()
    if isinstance(o, _enum.Enum):
        return o.value
    if hasattr(o, "model_dump"):
        return o.model_dump(mode="json")
    raise TypeError(f"Object of type {type(o).__name__} is not JSON serializable")


def _json_dumps(v) -> str:
    import json

    return json.dumps(v, default=_json_default, ensure_ascii=False)


_engine: Engine | None = None
_SessionLocal: sessionmaker | None = None


def make_engine(url: str, *, pool: bool = True) -> Engine:
    """Engine for a PostgreSQL URL (postgresql+psycopg://). Pool sizes come from settings (size them from the number
    of web + worker threads and the server's max_connections; the defaults are development values)."""
    if not url.startswith("postgresql"):
        raise RuntimeError("DATABASE_URL must be a PostgreSQL URL (postgresql+psycopg://user:password@host:5432/db)")
    s = get_settings()
    # Every session runs in UTC whatever the server's TimeZone setting (e.g. a Windows install defaulting to
    # Asia/Calcutta), so timestamptz values come back in UTC and audit hashes recompute identically.
    kwargs: dict = {"future": True, "json_serializer": _json_dumps, "pool_pre_ping": True,
                    "connect_args": {"options": "-c timezone=UTC"}}
    if pool:
        kwargs.update(pool_size=s.database_pool_size, max_overflow=s.database_max_overflow,
                      pool_timeout=s.database_pool_timeout, pool_recycle=s.database_pool_recycle)
    return create_engine(url, **kwargs)


def init_engine(url: str | None = None) -> Engine:
    global _engine, _SessionLocal
    if _engine is not None:
        _engine.dispose()
    _engine = make_engine(url or get_settings().database_url)
    _SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False, future=True)
    return _engine


def engine() -> Engine:
    if _engine is None:
        init_engine()
    return _engine  # type: ignore[return-value]


def dispose_engine() -> None:
    """Graceful shutdown: close pooled connections."""
    global _engine, _SessionLocal
    if _engine is not None:
        _engine.dispose()
    _engine, _SessionLocal = None, None


def SessionLocal() -> Session:
    if _SessionLocal is None:
        init_engine()
    return _SessionLocal()  # type: ignore[misc]


@contextmanager
def session_scope() -> Iterator[Session]:
    """Unit of work: one transaction; commit on success, roll back on any error, always close."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_db() -> Iterator[Session]:
    """Request-scoped session (FastAPI dependency). Routes commit explicitly; anything uncommitted is rolled back."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def qualified(table: str) -> str:
    """'quotations' -> 'sales.quotations' (for the few raw SQL statements and tooling)."""
    return f"{TABLE_SCHEMAS[table]}.{table}"
