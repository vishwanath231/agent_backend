"""Standalone business data guard (owner decision 05-Dec-2026: no ERP; master data is maintained in the application).

Pilot and production run in *standalone* mode: agents use only master records that are active AND maintained in the
application (data_mode='live'). Fixture/synthetic rows (data_mode='simulated') are never used, and the API refuses to
start when any are present. Missing or stale data is reported as unavailable; nothing is invented in its place.

Development and test keep the Chapter 13 fixtures (simulated) unless MASTER_DATA_STANDALONE=true (rehearsals, tests).
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.timeutil import aware, now

LIVE = "live"
SOURCE = "standalone"  # source_system of application-maintained rows


def standalone() -> bool:
    s = get_settings()
    return s.is_live or s.master_data_standalone


def usable(row) -> bool:
    """A master record may drive business execution: present and active; in standalone mode also application-maintained."""
    if row is None or not bool(getattr(row, "active", True)):
        return False
    return not standalone() or getattr(row, "data_mode", LIVE) == LIVE


def where_usable(model) -> list:
    """SQL conditions equivalent to usable() for a select over `model`."""
    conds = [model.active.is_(True)] if hasattr(model, "active") else []
    if standalone() and hasattr(model, "data_mode"):
        conds.append(model.data_mode == LIVE)
    return conds


def limits(db: Session) -> dict:
    from app.platform import policies

    return policies.get(db, "master_data")


def stale(ts: datetime | None, max_age_days: int | float | None) -> bool:
    """True when the timestamp is missing or older than the limit (limit None/0 = no age limit)."""
    if not max_age_days:
        return False
    return ts is None or now() - aware(ts) > timedelta(days=float(max_age_days))


def simulated_counts(db: Session) -> dict[str, int]:
    """Synthetic (fixture) rows per master table. Must be all zero in pilot/production."""
    from app.models.master import BomLine, FxRate, Item, PriceListEntry, Routing, StockBalance
    from app.models.procurement import PurchaseHistory, Supplier, SupplierItem
    from app.models.sales import Customer, CustomerContact

    out = {}
    for m in (Customer, CustomerContact, Item, Supplier, SupplierItem, PurchaseHistory, StockBalance, PriceListEntry, FxRate,
              BomLine, Routing):
        n = db.execute(select(func.count()).select_from(m).where(m.data_mode != LIVE)).scalar()
        if n:
            out[m.__tablename__] = n
    return out
