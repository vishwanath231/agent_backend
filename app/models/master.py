"""Master / reference data. Development/test: Chapter 13 fixtures (data_mode=simulated). Pilot/production: maintained in
the application (Master Data, `app/platform/mdm.py`; data_mode=live, source_system=standalone). ERP is not applicable."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models.common import Audited, Projection


class Item(Base, Audited, Projection):
    __tablename__ = "items"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # ALU-HSG-120
    description: Mapped[str] = mapped_column(String(300))
    item_type: Mapped[str] = mapped_column(String(10))  # FG|RM
    uom: Mapped[str] = mapped_column(String(10))
    make_or_buy: Mapped[str] = mapped_column(String(5), default="make")
    spec: Mapped[str | None] = mapped_column(Text)
    drawing_ref: Mapped[str | None] = mapped_column(String(60))
    aliases: Mapped[list] = mapped_column(default=list)
    hsn: Mapped[str | None] = mapped_column(String(20))
    gst_pct: Mapped[Decimal] = mapped_column(default=Decimal("18"))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (
        UniqueConstraint("source_system", "external_ref"),
        CheckConstraint("item_type IN ('FG', 'RM', 'WIP')", name="item_type"),
        CheckConstraint("make_or_buy IN ('make', 'buy')", name="make_or_buy"),
        CheckConstraint("gst_pct >= 0 AND gst_pct <= 100", name="gst_pct_range"),
        CheckConstraint("data_mode IN ('live', 'simulated')", name="data_mode"),
    )


class StockBalance(Base, Audited, Projection):
    __tablename__ = "stock_balances"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    item_id: Mapped[str] = mapped_column(ForeignKey("master_data.items.id"))
    plant: Mapped[str] = mapped_column(String(10))
    on_hand: Mapped[Decimal] = mapped_column()
    reserved: Mapped[Decimal] = mapped_column(default=Decimal("0"))
    blocked: Mapped[Decimal] = mapped_column(default=Decimal("0"))
    rejected: Mapped[Decimal] = mapped_column(default=Decimal("0"))
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    __table_args__ = (
        UniqueConstraint("item_id", "plant"),
        CheckConstraint("on_hand >= 0 AND reserved >= 0 AND blocked >= 0 AND rejected >= 0", name="qty_non_negative"),
        CheckConstraint("data_mode IN ('live', 'simulated')", name="data_mode"),
    )


class BomLine(Base, Audited, Projection):
    __tablename__ = "bom_lines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    parent_item_id: Mapped[str] = mapped_column(ForeignKey("master_data.items.id"), index=True)
    component_item_id: Mapped[str] = mapped_column(ForeignKey("master_data.items.id"), index=True)
    usage_per_unit: Mapped[Decimal] = mapped_column()
    scrap_pct: Mapped[Decimal] = mapped_column(default=Decimal("0"))
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    __table_args__ = (
        CheckConstraint("usage_per_unit > 0", name="usage_positive"),
        CheckConstraint("scrap_pct >= 0 AND scrap_pct < 100", name="scrap_pct_range"),
        CheckConstraint("data_mode IN ('live', 'simulated')", name="data_mode"),
    )


class Routing(Base, Audited, Projection):
    """Stub data for PRD.LEADTIME_ESTIMATE and FIN costing (AG-05/AG-08 stubs)."""

    __tablename__ = "routings"
    item_id: Mapped[str] = mapped_column(ForeignKey("master_data.items.id"), primary_key=True)
    capacity_per_day: Mapped[Decimal] = mapped_column()
    setup_days: Mapped[int] = mapped_column(Integer, default=1)
    queue_days: Mapped[int] = mapped_column(Integer, default=0)
    machine_cost_per_unit: Mapped[Decimal] = mapped_column()
    labour_cost_per_unit: Mapped[Decimal] = mapped_column()
    overhead_per_unit: Mapped[Decimal] = mapped_column()
    material_cost_basis_qty: Mapped[Decimal | None] = mapped_column()  # e.g. 0.84 kg incl. process loss
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    __table_args__ = (
        CheckConstraint("capacity_per_day > 0", name="capacity_positive"),
        CheckConstraint("machine_cost_per_unit >= 0 AND labour_cost_per_unit >= 0 AND overhead_per_unit >= 0",
                        name="costs_non_negative"),
        CheckConstraint("data_mode IN ('live', 'simulated')", name="data_mode"),
    )


class PriceListEntry(Base, Audited, Projection):
    __tablename__ = "price_list"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    item_id: Mapped[str] = mapped_column(ForeignKey("master_data.items.id"), index=True)
    customer_id: Mapped[str | None] = mapped_column(String(40))
    unit_price: Mapped[Decimal] = mapped_column()
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    valid_from: Mapped[date] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    __table_args__ = (
        CheckConstraint("unit_price >= 0", name="unit_price_non_negative"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_iso"),
        CheckConstraint("valid_to IS NULL OR valid_to >= valid_from", name="validity_range"),
        CheckConstraint("data_mode IN ('live', 'simulated')", name="data_mode"),
    )


class FxRate(Base, Audited, Projection):
    __tablename__ = "fx_rates"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    currency: Mapped[str] = mapped_column(String(3))
    rate_to_inr: Mapped[Decimal] = mapped_column()
    rate_date: Mapped[date] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(60))
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    __table_args__ = (
        UniqueConstraint("currency", "rate_date"),
        CheckConstraint("rate_to_inr > 0", name="rate_positive"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_iso"),
        CheckConstraint("data_mode IN ('live', 'simulated')", name="data_mode"),
    )


class MaterialShortage(Base, Audited):
    __tablename__ = "material_shortages"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # SHT-
    item_id: Mapped[str] = mapped_column(ForeignKey("master_data.items.id"), index=True)
    plant: Mapped[str] = mapped_column(String(10))
    required_qty: Mapped[Decimal] = mapped_column()
    available_qty: Mapped[Decimal] = mapped_column()
    incoming_qty: Mapped[Decimal] = mapped_column(default=Decimal("0"))
    shortage_qty: Mapped[Decimal] = mapped_column()
    uom: Mapped[str] = mapped_column(String(10))
    need_by: Mapped[date | None] = mapped_column(Date)
    demand_ref: Mapped[str | None] = mapped_column(String(60))
    demand_status: Mapped[str] = mapped_column(String(20), default="provisional")  # provisional|confirmed|cancelled
    reason: Mapped[str | None] = mapped_column(Text)
    calculation: Mapped[dict] = mapped_column(default=dict)
    status: Mapped[str] = mapped_column(String(20), default="open")  # open|pr_raised|closed
    dedupe_key: Mapped[str] = mapped_column(String(200), unique=True)
    data_mode: Mapped[str] = mapped_column(String(10), default="simulated")
    __table_args__ = (
        CheckConstraint("required_qty >= 0 AND available_qty >= 0 AND incoming_qty >= 0 AND shortage_qty >= 0",
                        name="qty_non_negative"),
        CheckConstraint("demand_status IN ('provisional', 'confirmed', 'cancelled')", name="demand_status"),
        CheckConstraint("data_mode IN ('live', 'simulated')", name="data_mode"),
    )
