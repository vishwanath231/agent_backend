"""Verify the live database against the code: revision, schemas, tables, types, constraints, triggers, privileges,
audit chain and seed presence. Read-only (runs every check in a transaction that is rolled back).

Usage (from backend/): python scripts/verify_database.py [--json]
Connects with DATABASE_URL (the runtime role). Exit code 0 = all checks passed.
"""
from __future__ import annotations

import _bootstrap  # noqa: F401

import json
import sys

from sqlalchemy import inspect, text

import app.models  # noqa: F401
from app.db import SCHEMAS, Base, SessionLocal, engine
from app.migrate import current_revision, head_revision


def main(argv: list[str]) -> int:
    results: list[tuple[str, bool, str]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        results.append((name, bool(ok), detail))

    eng = engine()
    with eng.connect() as c:
        rev, head = current_revision(c), head_revision()
        check("alembic revision at head", rev == head, f"current={rev} head={head}")
        who = c.execute(text("SELECT current_user, rolsuper, rolcreaterole, rolcreatedb FROM pg_roles "
                             "WHERE rolname = current_user")).one()
        check("runtime role is not a superuser / role or db creator", not (who[1] or who[2] or who[3]), f"user={who[0]}")
        ver = c.execute(text("SHOW server_version")).scalar()
        check("PostgreSQL server", True, f"version {ver}, database {c.execute(text('SELECT current_database()')).scalar()}")
        found = set(c.execute(text("SELECT nspname FROM pg_namespace")).scalars())
        check("logical schemas exist", set(SCHEMAS) <= found, f"missing={sorted(set(SCHEMAS) - found)}")

        insp = inspect(c)
        missing = []
        for t in Base.metadata.sorted_tables:
            if t.name not in insp.get_table_names(schema=t.schema):
                missing.append(t.fullname)
        check("all mapped tables exist in their schema", not missing, f"{len(Base.metadata.tables)} tables; missing={missing}")
        stray = c.execute(text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' "
                               "AND table_name <> 'alembic_version'")).scalars().all()
        check("no application tables in public", not stray, f"stray={stray}")

        bad_types = c.execute(text(
            "SELECT table_schema || '.' || table_name || '.' || column_name || ' ' || data_type "
            "FROM information_schema.columns WHERE table_schema = ANY(:s) AND (data_type IN ('real', 'double precision', 'json', "
            "'money', 'timestamp without time zone'))"), {"s": list(SCHEMAS)}).scalars().all()
        check("no float/money/json/naive-timestamp columns", not bad_types, "; ".join(bad_types))
        n_jsonb = c.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_schema = ANY(:s) "
                                 "AND data_type = 'jsonb'"), {"s": list(SCHEMAS)}).scalar()
        n_num = c.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_schema = ANY(:s) "
                               "AND data_type = 'numeric'"), {"s": list(SCHEMAS)}).scalar()
        check("JSONB payload columns / NUMERIC money and quantity columns", n_jsonb > 0 and n_num > 0,
              f"jsonb={n_jsonb} numeric={n_num}")

        counts = dict(c.execute(text(
            "SELECT contype, count(*) FROM pg_constraint k JOIN pg_namespace n ON n.oid = k.connamespace "
            "WHERE n.nspname = ANY(:s) GROUP BY contype"), {"s": list(SCHEMAS)}).all())
        check("constraints present (p/f/u/c)", all(counts.get(k, 0) > 0 for k in "pfuc"),
              f"pk={counts.get('p', 0)} fk={counts.get('f', 0)} unique={counts.get('u', 0)} check={counts.get('c', 0)}")
        cross = c.execute(text(
            "SELECT count(*) FROM pg_constraint k JOIN pg_class a ON a.oid = k.conrelid JOIN pg_class b ON b.oid = k.confrelid "
            "WHERE k.contype = 'f' AND a.relnamespace <> b.relnamespace")).scalar()
        check("cross-schema foreign keys", cross > 0, f"{cross} FK(s) cross schemas")

        trig = set(c.execute(text("SELECT tgname FROM pg_trigger WHERE NOT tgisinternal")).scalars())
        check("append-only triggers", {"trg_audit_log_immutable", "trg_artifact_snapshots_immutable"} <= trig,
              ", ".join(sorted(trig)))

        priv = c.execute(text(
            "SELECT has_table_privilege(current_user, 'audit.audit_log', 'INSERT'), "
            "has_table_privilege(current_user, 'audit.audit_log', 'UPDATE'), "
            "has_table_privilege(current_user, 'audit.audit_log', 'DELETE'), "
            "has_table_privilege(current_user, 'audit.audit_log', 'TRUNCATE'), "
            "has_schema_privilege(current_user, 'sales', 'CREATE'), "
            "has_table_privilege(current_user, 'sales.quotations', 'UPDATE')")).one()
        owner = c.execute(text("SELECT tableowner FROM pg_tables WHERE schemaname='audit' AND tablename='audit_log'")).scalar()
        if owner == who[0]:
            check("runtime privileges (least privilege)", False,
                  f"DATABASE_URL connects as the schema owner {owner}; use the agents_app role")
        else:
            check("runtime privileges (least privilege)", priv == (True, False, False, False, False, True),
                  "audit_log insert=%s update=%s delete=%s truncate=%s; CREATE in sales=%s; quotations update=%s" % tuple(priv))

    with SessionLocal() as db:
        from app.platform import audit

        ok, bad = audit.verify_chain(db)
        n_audit = db.execute(text("SELECT count(*) FROM audit.audit_log")).scalar()
        check("audit hash chain", ok, f"{n_audit} rows; first broken id={bad}")
        n_pol = db.execute(text("SELECT count(*) FROM governance.policies")).scalar()
        check("system seed (policies)", n_pol > 0, f"{n_pol} policies")
        sim = db.execute(text("SELECT count(*) FROM master_data.items WHERE data_mode <> 'simulated'")).scalar()
        n_items = db.execute(text("SELECT count(*) FROM master_data.items")).scalar()
        check("fixture masters labelled simulated", sim == 0, f"items={n_items}, non-simulated={sim}")
        rows = db.execute(text(
            "SELECT schemaname, sum(n_live_tup)::bigint FROM pg_stat_user_tables WHERE schemaname = ANY(:s) "
            "GROUP BY schemaname ORDER BY 1"), {"s": list(SCHEMAS)}).all()
        check("row estimate per schema", True, ", ".join(f"{s}={n}" for s, n in rows))
        db.rollback()

    if "--json" in argv:
        print(json.dumps([{"check": n, "ok": o, "detail": d} for n, o, d in results], indent=2))
    else:
        for n, o, d in results:
            print(f"[{'PASS' if o else 'FAIL'}] {n}" + (f" - {d}" if d else ""))
    failed = [n for n, o, _ in results if not o]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
