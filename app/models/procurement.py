"""AG-04 Procurement & Supplier tables."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models.common import Audited, Projection


class Supplier(Base, Audited, Projection):
    __tablename__ = "suppliers"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # SUP-011
    name: Mapped[str] = mapped_column(String(300))
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    email: Mapped[str] = mapped_column(String(200))
    domain: Mapped[str | None] = mapped_column(String(120), index=True)
    gstin: Mapped[str | None] = mapped_column(String(20))
    payment_terms_days: Mapped[int | None] = mapped_column(Integer)
    advance_pct: Mapped[Decimal | None] = mapped_column()
    city: Mapped[str | None] = mapped_column(String(80))
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    __table_args__ = (
        UniqueConstraint("source_system", "external_ref"),
        CheckConstraint("gstin IS NULL OR gstin ~ '^[0-9]{2}[A-Z0-9]{13}$'", name="gstin_format"),
        CheckConstraint("advance_pct IS NULL OR (advance_pct >= 0 AND advance_pct <= 100)", name="advance_pct_range"),
        CheckConstraint("payment_terms_days IS NULL OR payment_terms_days >= 0", name="payment_terms_non_negative"),
        CheckConstraint("data_mode IN ('live', 'simulated')", name="data_mode"),
    )


class SupplierItem(Base, Audited, Projection):
    __tablename__ = "supplier_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    supplier_id: Mapped[str] = mapped_column(ForeignKey("master_data.suppliers.id"))
    item_id: Mapped[str] = mapped_column(ForeignKey("master_data.items.id"), index=True)
    approved_for_item: Mapped[bool] = mapped_column(Boolean, default=True)
    lead_time_days: Mapped[int | None] = mapped_column(Integer)
    moq: Mapped[Decimal | None] = mapped_column()
    lot_size: Mapped[Decimal | None] = mapped_column()
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    __table_args__ = (
        UniqueConstraint("supplier_id", "item_id"),
        CheckConstraint("moq IS NULL OR moq > 0", name="moq_positive"),
        CheckConstraint("lot_size IS NULL OR lot_size > 0", name="lot_size_positive"),
        CheckConstraint("lead_time_days IS NULL OR lead_time_days >= 0", name="lead_time_non_negative"),
        CheckConstraint("data_mode IN ('live', 'simulated')", name="data_mode"),
    )


class PurchaseHistory(Base, Audited, Projection):
    __tablename__ = "purchase_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    supplier_id: Mapped[str] = mapped_column(ForeignKey("master_data.suppliers.id"), index=True)
    item_id: Mapped[str] = mapped_column(ForeignKey("master_data.items.id"))
    po_ref: Mapped[str] = mapped_column(String(40))
    po_date: Mapped[date] = mapped_column(Date)
    qty: Mapped[Decimal] = mapped_column()
    unit_price: Mapped[Decimal] = mapped_column()
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    due_date: Mapped[date | None] = mapped_column(Date)
    received_date: Mapped[date | None] = mapped_column(Date)
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    __table_args__ = (
        UniqueConstraint("po_ref", "item_id"),
        Index(None, "item_id", text("po_date DESC")),  # 16.3.16 (item_id, po_date DESC)
        CheckConstraint("qty > 0", name="qty_positive"),
        CheckConstraint("unit_price >= 0", name="unit_price_non_negative"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_iso"),
        CheckConstraint("data_mode IN ('live', 'simulated')", name="data_mode"),
    )


class QualityIncident(Base, Audited, Projection):
    __tablename__ = "quality_incidents"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    supplier_id: Mapped[str] = mapped_column(ForeignKey("master_data.suppliers.id"), index=True)
    item_id: Mapped[str | None] = mapped_column(String(40))
    incident_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="closed")
    summary: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (CheckConstraint("data_mode IN ('live', 'simulated')", name="data_mode"),)


class SupplierPerformance(Base, Audited):
    """Computed by JOB-11 (OTD% over 12 months, incidents) - platform computed per P-03 §2.3."""

    __tablename__ = "supplier_performance"
    supplier_id: Mapped[str] = mapped_column(ForeignKey("master_data.suppliers.id"), primary_key=True)
    otd_pct: Mapped[Decimal | None] = mapped_column()
    on_time: Mapped[int] = mapped_column(Integer, default=0)
    due: Mapped[int] = mapped_column(Integer, default=0)
    incidents_12m: Mapped[int] = mapped_column(Integer, default=0)
    open_incidents: Mapped[int] = mapped_column(Integer, default=0)
    delay_repeats: Mapped[int] = mapped_column(Integer, default=0)
    computed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProcurementRequirement(Base, Audited):
    """16.3.18: material requirement raised from a shortage (AG-03 -> AG-04 contract) before it becomes a PR.

    One open requirement per (item, plant, need-by) - the dedupe key is unique while open (partial index), so a repeated
    shortage event never creates a second requirement (IN-BR-06). demand_type follows the shortage's demand status
    (provisional until the customer order is confirmed, OQ-12)."""

    __tablename__ = "procurement_requirements"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # REQ-2026-0001
    shortage_id: Mapped[str | None] = mapped_column(ForeignKey("master_data.material_shortages.id"), index=True)
    item_id: Mapped[str | None] = mapped_column(ForeignKey("master_data.items.id"), index=True)
    plant: Mapped[str] = mapped_column(String(10), default="P1")
    qty: Mapped[Decimal | None] = mapped_column()
    uom: Mapped[str | None] = mapped_column(String(10))
    need_by: Mapped[date | None] = mapped_column(Date)
    demand_ref: Mapped[str | None] = mapped_column(String(60), index=True)
    demand_type: Mapped[str] = mapped_column(String(20), default="provisional")  # provisional|confirmed
    status: Mapped[str] = mapped_column(String(20), default="open")  # open|converted|cancelled
    dedupe_key: Mapped[str] = mapped_column(String(200))
    pr_id: Mapped[str | None] = mapped_column(String(40), index=True)  # set when converted (no FK: PR refers back)
    trace_id: Mapped[str | None] = mapped_column(String(40), index=True)
    __table_args__ = (
        Index("uq_procurement_requirements_dedupe_open", "dedupe_key", unique=True,
              postgresql_where=text("status = 'open'")),
        CheckConstraint("demand_type IN ('provisional', 'confirmed')", name="demand_type"),
        CheckConstraint("status IN ('open', 'converted', 'cancelled')", name="status"),
        CheckConstraint("qty IS NULL OR qty > 0", name="qty_positive"),
    )


class PurchaseRequisition(Base, Audited):
    __tablename__ = "purchase_requisitions"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # PR-2026-0087
    status: Mapped[str] = mapped_column(String(20), default="draft")
    source: Mapped[str] = mapped_column(String(20), default="shortage")  # shortage|manual
    requirement_id: Mapped[str | None] = mapped_column(ForeignKey("procurement.procurement_requirements.id"), index=True)
    shortage_id: Mapped[str | None] = mapped_column(ForeignKey("master_data.material_shortages.id"), index=True)
    demand_ref: Mapped[str | None] = mapped_column(String(60))
    demand_status: Mapped[str] = mapped_column(String(20), default="provisional")
    plant: Mapped[str] = mapped_column(String(10), default="P1")
    reason: Mapped[str | None] = mapped_column(Text)
    calculation: Mapped[dict] = mapped_column(default=dict)
    missing_fields: Mapped[list] = mapped_column(default=list)
    validation: Mapped[dict] = mapped_column(default=dict)
    requested_by: Mapped[str | None] = mapped_column(String(40))
    dedupe_key: Mapped[str | None] = mapped_column(String(200), unique=True)
    workflow_id: Mapped[str | None] = mapped_column(String(40))
    trace_id: Mapped[str | None] = mapped_column(String(40), index=True)
    __table_args__ = (
        CheckConstraint("source IN ('shortage', 'manual')", name="source"),
        CheckConstraint("demand_status IN ('provisional', 'confirmed', 'cancelled')", name="demand_status"),
    )


class PrLine(Base, Audited):
    __tablename__ = "pr_lines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pr_id: Mapped[str] = mapped_column(ForeignKey("procurement.purchase_requisitions.id"), index=True)
    item_id: Mapped[str | None] = mapped_column(ForeignKey("master_data.items.id"), index=True)
    item_text: Mapped[str | None] = mapped_column(Text)
    spec: Mapped[str | None] = mapped_column(Text)
    shortage_qty: Mapped[Decimal | None] = mapped_column()
    qty: Mapped[Decimal | None] = mapped_column()
    uom: Mapped[str | None] = mapped_column(String(10))
    need_by: Mapped[date | None] = mapped_column(Date)
    __table_args__ = (
        CheckConstraint("qty IS NULL OR qty > 0", name="qty_positive"),  # 16.3.20 (NULL while needs_info)
        CheckConstraint("shortage_qty IS NULL OR shortage_qty >= 0", name="shortage_non_negative"),
    )


class Rfq(Base, Audited):
    __tablename__ = "rfqs"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # RFQ-
    pr_id: Mapped[str] = mapped_column(ForeignKey("procurement.purchase_requisitions.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|pending_approval|open|closed|cancelled
    version: Mapped[int] = mapped_column(Integer, default=1)
    due_date: Mapped[date | None] = mapped_column(Date)
    item_id: Mapped[str | None] = mapped_column(ForeignKey("master_data.items.id"), index=True)
    qty: Mapped[Decimal | None] = mapped_column()
    uom: Mapped[str | None] = mapped_column(String(10))
    need_by: Mapped[date | None] = mapped_column(Date)
    spec: Mapped[str | None] = mapped_column(Text)
    delivery_place: Mapped[str] = mapped_column(String(200), default="Plant P1, Hosur")
    approval_id: Mapped[str | None] = mapped_column(ForeignKey("governance.approvals.id"), index=True)
    content_hash: Mapped[str | None] = mapped_column(String(64))
    workflow_id: Mapped[str | None] = mapped_column(String(40))
    __table_args__ = (
        Index(None, "status", "due_date"),  # 16.3.21 (status, due_date) for JOB-03
        CheckConstraint("qty IS NULL OR qty > 0", name="qty_positive"),
        CheckConstraint("version >= 1", name="version_positive"),
    )


class RfqSupplier(Base, Audited):
    __tablename__ = "rfq_suppliers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rfq_id: Mapped[str] = mapped_column(ForeignKey("procurement.rfqs.id"), index=True)
    supplier_id: Mapped[str] = mapped_column(ForeignKey("master_data.suppliers.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="draft")
    email_subject: Mapped[str | None] = mapped_column(String(500))
    email_body: Mapped[str | None] = mapped_column(Text)
    thread_id: Mapped[str | None] = mapped_column(String(40))
    sent_message_id: Mapped[str | None] = mapped_column(String(250))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reminders_sent: Mapped[int] = mapped_column(Integer, default=0)
    exception_reason: Mapped[str | None] = mapped_column(Text)  # unapproved supplier included on purpose
    __table_args__ = (UniqueConstraint("rfq_id", "supplier_id"),)


class SupplierQuotation(Base, Audited):
    __tablename__ = "supplier_quotations"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # SQ-
    rfq_id: Mapped[str | None] = mapped_column(ForeignKey("procurement.rfqs.id"), index=True)
    supplier_id: Mapped[str | None] = mapped_column(ForeignKey("master_data.suppliers.id"), index=True)
    status: Mapped[str] = mapped_column(String(30), default="received", index=True)
    source_type: Mapped[str] = mapped_column(String(10))  # email|pdf|xlsx
    source_message_id: Mapped[str | None] = mapped_column(ForeignKey("integration.mail_messages.id"), index=True)
    source_artifact_id: Mapped[str | None] = mapped_column(ForeignKey("platform.artifacts.id"), index=True)
    item_id: Mapped[str | None] = mapped_column(ForeignKey("master_data.items.id"), index=True)
    qty: Mapped[Decimal | None] = mapped_column()
    uom: Mapped[str | None] = mapped_column(String(10))
    unit_price: Mapped[Decimal | None] = mapped_column()
    currency: Mapped[str | None] = mapped_column(String(3))
    freight: Mapped[Decimal | None] = mapped_column()
    other_charges: Mapped[Decimal | None] = mapped_column()
    tax_amount: Mapped[Decimal | None] = mapped_column()
    tax_pct: Mapped[Decimal | None] = mapped_column()
    total: Mapped[Decimal | None] = mapped_column()
    lead_time_days: Mapped[int | None] = mapped_column(Integer)
    payment_terms: Mapped[str | None] = mapped_column(String(200))
    credit_days: Mapped[int | None] = mapped_column(Integer)
    advance_pct: Mapped[Decimal | None] = mapped_column()
    valid_until: Mapped[date | None] = mapped_column(Date)
    spec_match: Mapped[str | None] = mapped_column(String(10))  # Y|N|partial
    spec_deviation: Mapped[str | None] = mapped_column(Text)
    landed_unit_cost: Mapped[Decimal | None] = mapped_column()
    landed_components: Mapped[dict] = mapped_column(default=dict)
    field_sources: Mapped[dict] = mapped_column(default=dict)
    missing_fields: Mapped[list] = mapped_column(default=list)
    conflicts: Mapped[list] = mapped_column(default=list)
    confidence: Mapped[Decimal | None] = mapped_column()
    reviewed_by: Mapped[str | None] = mapped_column(String(40))
    __table_args__ = (
        CheckConstraint("source_type IN ('email', 'pdf', 'xlsx')", name="source_type"),
        CheckConstraint("qty IS NULL OR qty > 0", name="qty_positive"),
        CheckConstraint("(unit_price IS NULL OR unit_price >= 0) AND (freight IS NULL OR freight >= 0) AND "
                        "(other_charges IS NULL OR other_charges >= 0) AND (tax_amount IS NULL OR tax_amount >= 0) AND "
                        "(total IS NULL OR total >= 0)", name="amounts_non_negative"),
        CheckConstraint("currency IS NULL OR currency ~ '^[A-Z]{3}$'", name="currency_iso"),
    )


class Comparison(Base, Audited):
    __tablename__ = "comparisons"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # CMP-
    rfq_id: Mapped[str] = mapped_column(ForeignKey("procurement.rfqs.id"), unique=True)
    status: Mapped[str] = mapped_column(String(20), default="ready")  # ready|recommended|selected
    weights: Mapped[dict] = mapped_column(default=dict)
    recommended_supplier_id: Mapped[str | None] = mapped_column(String(40))
    recommendation_reasons: Mapped[list] = mapped_column(default=list)
    selected_supplier_id: Mapped[str | None] = mapped_column(String(40))
    selected_quotation_id: Mapped[str | None] = mapped_column(String(40))
    selection_reason: Mapped[str | None] = mapped_column(Text)
    selection_approval_id: Mapped[str | None] = mapped_column(String(40))
    content_hash: Mapped[str | None] = mapped_column(String(64))
    as_of: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ComparisonRow(Base, Audited):
    __tablename__ = "comparison_rows"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    comparison_id: Mapped[str] = mapped_column(ForeignKey("procurement.comparisons.id"), index=True)
    supplier_quotation_id: Mapped[str] = mapped_column(ForeignKey("procurement.supplier_quotations.id"), index=True)
    supplier_id: Mapped[str | None] = mapped_column(ForeignKey("master_data.suppliers.id"), index=True)
    eligible: Mapped[bool] = mapped_column(Boolean, default=True)
    ineligible_reason: Mapped[str | None] = mapped_column(Text)
    scores: Mapped[dict] = mapped_column(default=dict)
    total_score: Mapped[Decimal | None] = mapped_column()
    rank: Mapped[int | None] = mapped_column(Integer)
    recommended: Mapped[bool] = mapped_column(Boolean, default=False)
    columns: Mapped[dict] = mapped_column(default=dict)  # AG-04 §8.1 default columns
    risk_flags: Mapped[list] = mapped_column(default=list)


class PurchaseOrder(Base, Audited):
    __tablename__ = "purchase_orders"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # PO-2026-0412
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="draft")
    supplier_id: Mapped[str] = mapped_column(ForeignKey("master_data.suppliers.id"), index=True)
    comparison_id: Mapped[str] = mapped_column(ForeignKey("procurement.comparisons.id"), index=True)
    supplier_quotation_id: Mapped[str] = mapped_column(ForeignKey("procurement.supplier_quotations.id"), index=True)
    pr_id: Mapped[str] = mapped_column(ForeignKey("procurement.purchase_requisitions.id"), index=True)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    subtotal: Mapped[Decimal] = mapped_column(default=Decimal("0"))
    freight: Mapped[Decimal] = mapped_column(default=Decimal("0"))
    tax_total: Mapped[Decimal] = mapped_column(default=Decimal("0"))
    grand_total: Mapped[Decimal] = mapped_column(default=Decimal("0"))
    payment_terms: Mapped[str | None] = mapped_column(String(200))
    delivery_place: Mapped[str | None] = mapped_column(String(200))
    need_by: Mapped[date | None] = mapped_column(Date)
    committed_date: Mapped[date | None] = mapped_column(Date)
    eta: Mapped[date | None] = mapped_column(Date, index=True)
    content_hash: Mapped[str | None] = mapped_column(String(64))
    approval_id: Mapped[str | None] = mapped_column(ForeignKey("governance.approvals.id"), index=True)
    pdf_artifact_id: Mapped[str | None] = mapped_column(ForeignKey("platform.artifacts.id"), index=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_message_id: Mapped[str | None] = mapped_column(String(250))
    thread_id: Mapped[str | None] = mapped_column(String(40))
    erp_ref: Mapped[str | None] = mapped_column(String(40))
    workflow_id: Mapped[str | None] = mapped_column(String(40))
    __table_args__ = (
        Index(None, "status"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("subtotal >= 0 AND freight >= 0 AND tax_total >= 0 AND grand_total >= 0", name="totals_non_negative"),
        CheckConstraint("scale(subtotal) <= 2 AND scale(freight) <= 2 AND scale(tax_total) <= 2 AND scale(grand_total) <= 2",
                        name="totals_scale"),
        CheckConstraint("grand_total = subtotal + freight + tax_total", name="totals_foot"),  # PR-BR-09
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_iso"),
    )


class PoLine(Base, Audited):
    __tablename__ = "po_lines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    po_id: Mapped[str] = mapped_column(ForeignKey("procurement.purchase_orders.id"), index=True)
    line_no: Mapped[int] = mapped_column(Integer)
    item_id: Mapped[str] = mapped_column(ForeignKey("master_data.items.id"), index=True)
    description: Mapped[str] = mapped_column(Text)
    qty: Mapped[Decimal] = mapped_column()
    uom: Mapped[str] = mapped_column(String(10))
    unit_price: Mapped[Decimal] = mapped_column()
    amount: Mapped[Decimal] = mapped_column()
    gst_pct: Mapped[Decimal] = mapped_column(default=Decimal("18"))
    __table_args__ = (
        UniqueConstraint("po_id", "line_no"),
        CheckConstraint("qty > 0", name="qty_positive"),
        CheckConstraint("unit_price >= 0 AND scale(unit_price) <= 4", name="unit_price"),
        CheckConstraint("amount >= 0 AND scale(amount) <= 2", name="amount"),
        CheckConstraint("gst_pct >= 0 AND gst_pct <= 100", name="gst_pct_range"),
    )


class PoConfirmation(Base, Audited):
    __tablename__ = "po_confirmations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    po_id: Mapped[str] = mapped_column(ForeignKey("procurement.purchase_orders.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # confirmation|eta_update
    eta: Mapped[date | None] = mapped_column(Date)
    source_message_id: Mapped[str | None] = mapped_column(ForeignKey("integration.mail_messages.id"), index=True)
    source_text: Mapped[str | None] = mapped_column(Text)
    recorded_by: Mapped[str | None] = mapped_column(String(40))


class DelayRecord(Base, Audited):
    __tablename__ = "delay_records"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # DLY-
    po_id: Mapped[str] = mapped_column(ForeignKey("procurement.purchase_orders.id"), index=True)
    committed_date: Mapped[date | None] = mapped_column(Date)
    new_eta: Mapped[date | None] = mapped_column(Date)
    slip_days: Mapped[int] = mapped_column(Integer, default=0)
    severity: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(20), default="open")
    affected: Mapped[dict] = mapped_column(default=dict)
    followup_draft: Mapped[str | None] = mapped_column(Text)
    workflow_id: Mapped[str | None] = mapped_column(String(40))


ACTIVE_SFU_SQL = "'drafted', 'pending_approval', 'approved', 'changes_requested', 'rejected', 'failed'"


class SupplierFollowup(Base, Audited):
    """S-3 (review findings F-02, M-02, M-03): a supplier RFQ reminder (PR-BR-07, same RFQ thread) or a WF-04 delay
    follow-up (same PO thread). The agent drafts it; it is sent only through the execution service after an
    AP-SUP-FUP-SEND approval bound to this exact message (recipient, subject, body, attachments, content version).

    Reuse check: sales.followups is tied to a quotation (NOT NULL FK), rfq_suppliers holds the RFQ email itself, and
    delay_records.followup_draft is bare text; none can carry a versioned, approval-bound message per send."""

    __tablename__ = "supplier_followups"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # SFU-2026-0001
    kind: Mapped[str] = mapped_column(String(20))  # rfq_reminder | delay_followup
    supplier_id: Mapped[str] = mapped_column(ForeignKey("master_data.suppliers.id"), index=True)
    rfq_id: Mapped[str | None] = mapped_column(ForeignKey("procurement.rfqs.id"), index=True)
    po_id: Mapped[str | None] = mapped_column(ForeignKey("procurement.purchase_orders.id"), index=True)
    delay_id: Mapped[str | None] = mapped_column(ForeignKey("procurement.delay_records.id"), index=True)
    sequence: Mapped[int] = mapped_column(Integer, default=1)  # reminder number for this RFQ supplier
    subject: Mapped[str] = mapped_column(String(500))
    body: Mapped[str] = mapped_column(Text)
    attachments: Mapped[list] = mapped_column(default=list)  # [{filename, artifact_id}] (none drafted today)
    thread_id: Mapped[str | None] = mapped_column(String(40))
    in_reply_to: Mapped[str | None] = mapped_column(String(250))
    content_version: Mapped[int] = mapped_column(Integer, default=1)
    # drafted|pending_approval|approved|changes_requested|rejected|sent|failed|cancelled
    status: Mapped[str] = mapped_column(String(20), default="drafted")
    approval_id: Mapped[str | None] = mapped_column(ForeignKey("governance.approvals.id"), index=True)
    execution_id: Mapped[str | None] = mapped_column(ForeignKey("integration.executions.id"), index=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dedupe_key: Mapped[str] = mapped_column(String(200), unique=True)
    trace_id: Mapped[str | None] = mapped_column(String(40), index=True)
    __table_args__ = (
        Index(None, "status"),
        CheckConstraint("kind IN ('rfq_reminder', 'delay_followup')", name="kind_valid"),
        CheckConstraint("status IN ('drafted', 'pending_approval', 'approved', 'changes_requested', 'rejected', 'sent', "
                        "'failed', 'cancelled')", name="status_valid"),
        CheckConstraint("(kind = 'rfq_reminder' AND rfq_id IS NOT NULL) OR "
                        "(kind = 'delay_followup' AND po_id IS NOT NULL AND delay_id IS NOT NULL)", name="target_present"),
        CheckConstraint("content_version >= 1", name="content_version_positive"),
        CheckConstraint("sequence >= 1", name="sequence_positive"),
        CheckConstraint("status <> 'sent' OR (execution_id IS NOT NULL AND sent_at IS NOT NULL)", name="sent_has_execution"),
        # 2.3: one ACTIVE follow-up per business reference, not per supplier: a supplier with several RFQs / POs gets
        # one open reminder per RFQ and one open follow-up per delay record. Sent/cancelled rows do not count.
        Index("uq_supplier_followups_open_reminder", "rfq_id", "supplier_id", unique=True,
              postgresql_where=text(f"kind = 'rfq_reminder' AND status IN ({ACTIVE_SFU_SQL})")),
        Index("uq_supplier_followups_open_delay", "delay_id", unique=True,
              postgresql_where=text(f"kind = 'delay_followup' AND status IN ({ACTIVE_SFU_SQL})")),
    )
