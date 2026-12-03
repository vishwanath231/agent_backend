"""Business ID sequences: PREFIX-yyyy-nnnn (Ch 16). Allocated inside the caller's transaction."""
from __future__ import annotations

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.timeutil import now
from app.models.platform import Sequence

WIDTH = {"ENQ": 6, "TSK": 7, "EVT": 7, "MSG": 6, "THR": 6, "ART": 6, "WF": 6, "EXE": 6}


def next_id(db: Session, prefix: str, year: int | None = None) -> str:
    year = year or now().year
    # One atomic upsert: no gap or duplicate even when two workers allocate the first id of a year together.
    db.flush()
    value = db.execute(
        pg_insert(Sequence).values(prefix=prefix, year=year, value=1)
        .on_conflict_do_update(index_elements=["prefix", "year"], set_={"value": Sequence.value + 1})
        .returning(Sequence.value)
    ).scalar_one()
    cached = db.identity_map.get(db.identity_key(Sequence, (prefix, year)))  # keep ORM copy in step
    if cached is not None:
        db.expire(cached)
    return f"{prefix}-{year}-{value:0{WIDTH.get(prefix, 4)}d}"


def set_floor(db: Session, prefix: str, year: int, value: int) -> None:
    """Seed helper so the demo continues numbering after fixture IDs (e.g. QUO-2026-0141)."""
    row = db.get(Sequence, (prefix, year))
    if row is None:
        db.add(Sequence(prefix=prefix, year=year, value=value))
    elif row.value < value:
        row.value = value
