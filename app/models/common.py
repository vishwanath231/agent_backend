from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.timeutil import now


class Audited:
    """Audit columns required on every business table (Ch 16)."""

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    created_by: Mapped[str | None] = mapped_column(String(64), default="system")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    updated_by: Mapped[str | None] = mapped_column(String(64), default="system")
    row_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


def touch(obj: Audited, actor: str = "system") -> None:
    """Bump optimistic-lock version and updater (If-Match uses row_version)."""
    obj.row_version = (obj.row_version or 0) + 1
    obj.updated_by = actor
    obj.updated_at = now()


class Projection:
    """Provenance for read projections of records owned by another system (ERP, CRM, AG-03 stub) - Ch 16.2, P-03 §3/§8.

    external_ref + source_system identify the record in its system of record; as_of says how fresh the copy is
    (NOT NULL, P-03 §3); data_mode says whether it came from a live adapter or a fixture/simulator."""

    external_ref: Mapped[str | None] = mapped_column(String(80))
    source_system: Mapped[str] = mapped_column(String(30), default="fixture")
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    data_mode: Mapped[str] = mapped_column(String(10), default="simulated")  # live|simulated
