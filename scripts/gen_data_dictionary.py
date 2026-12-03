"""Regenerate docs/database/data-dictionary.md and docs/database/erd.md from the SQLAlchemy models.
Usage (from backend/): python scripts/gen_data_dictionary.py   (no database connection needed)"""
from __future__ import annotations

import _bootstrap  # noqa: F401

import os
from pathlib import Path

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://unused:unused@localhost:1/unused")

from sqlalchemy import CheckConstraint, Index, UniqueConstraint  # noqa: E402
from sqlalchemy.dialects import postgresql  # noqa: E402

import app.models  # noqa: E402,F401
from app.db import SCHEMAS, Base  # noqa: E402

DOCS = Path(__file__).resolve().parents[1] / "docs" / "database"
dialect = postgresql.dialect()


def _type(col) -> str:
    try:
        return str(col.type.compile(dialect=dialect)).replace("VARCHAR", "varchar").lower()
    except Exception:  # noqa: BLE001
        return type(col.type).__name__.lower()


def data_dictionary() -> str:
    out = ["# Data dictionary", "", "Generated from `app.models` by `backend/scripts/gen_data_dictionary.py`; do not edit by hand.",
           "Types are PostgreSQL types (`numeric` = exact decimal, `jsonb`, `timestamp with time zone`).", ""]
    by_schema: dict[str, list] = {}
    for t in Base.metadata.sorted_tables:
        by_schema.setdefault(t.schema, []).append(t)
    for s in SCHEMAS:
        out += [f"## Schema `{s}`", ""]
        for t in sorted(by_schema.get(s, []), key=lambda x: x.name):
            out += [f"### `{t.fullname}`", ""]
            doc = (t.comment or "").strip()
            if doc:
                out += [doc, ""]
            out += ["| Column | Type | Null | Key / reference |", "|---|---|---|---|"]
            for c in t.columns:
                keys = []
                if c.primary_key:
                    keys.append("PK")
                for fk in c.foreign_keys:
                    keys.append(f"FK -> `{fk.target_fullname}`")
                if c.unique:
                    keys.append("unique")
                out.append(f"| `{c.name}` | {_type(c)} | {'yes' if c.nullable else 'no'} | {', '.join(keys)} |")
            checks = [c for c in t.constraints if isinstance(c, CheckConstraint)]
            uniques = [c for c in t.constraints if isinstance(c, UniqueConstraint) and len(c.columns) > 1]
            idx = [i for i in t.indexes if isinstance(i, Index)]
            if uniques or checks or idx:
                out.append("")
            for u in uniques:
                out.append(f"- unique ({', '.join(c.name for c in u.columns)})")
            for c in checks:
                out.append(f"- check `{c.name}`: `{c.sqltext}`")
            for i in idx:
                where = i.dialect_options["postgresql"].get("where")
                cols = ", ".join(str(e) for e in i.expressions)
                out.append(f"- {'unique ' if i.unique else ''}index `{i.name}` ({cols})" + (f" where `{where}`" if where is not None else ""))
            out.append("")
    return "\n".join(out)


def erd() -> str:
    out = ["# Entity-relationship diagram", "",
           "Generated from `app.models` by `backend/scripts/gen_data_dictionary.py`. One diagram per area; tables are",
           "named `schema__table` (Mermaid identifiers cannot contain dots). Only key columns are shown;",
           "see data-dictionary.md for every column.", ""]
    areas = [("Sales flow and its references", {"sales", "master_data", "identity"}),
             ("Procurement flow and its references", {"procurement", "master_data"}),
             ("Governance, integration, runtime and audit", {"governance", "integration", "agent_runtime", "platform", "audit", "identity"})]
    for title, schemas in areas:
        out += [f"## {title}", "", "```mermaid", "erDiagram"]
        tables = [t for t in Base.metadata.sorted_tables if t.schema in schemas]
        names = {t.fullname for t in tables}
        for t in tables:
            focus = title.split()[0].lower()
            if t.schema == "master_data" and focus in {"sales", "procurement"}:
                cols = [c for c in t.columns if c.primary_key]
            else:
                cols = [c for c in t.columns if c.primary_key or c.foreign_keys][:8]
            out.append(f"  {t.schema}__{t.name} {{")
            for c in cols:
                kind = "PK" if c.primary_key else "FK"
                out.append(f"    {_type(c).split('(')[0].replace(' ', '_')} {c.name} {kind}")
            out.append("  }")
        for t in tables:
            for fk in t.foreign_keys:
                tgt = fk.column.table
                if tgt.fullname in names:
                    out.append(f"  {tgt.schema}__{tgt.name} ||--o{{ {t.schema}__{t.name} : \"{fk.parent.name}\"")
        out += ["```", ""]
    return "\n".join(out)


if __name__ == "__main__":
    DOCS.mkdir(parents=True, exist_ok=True)
    (DOCS / "data-dictionary.md").write_text(data_dictionary(), encoding="utf-8")
    (DOCS / "erd.md").write_text(erd(), encoding="utf-8")
    print(f"wrote {DOCS / 'data-dictionary.md'} and {DOCS / 'erd.md'} ({len(Base.metadata.tables)} tables)")
