"""AG-02 Sales & CRM tables."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models.common import Audited, Projection


class Customer(Base, Audited, Projection):
    __tablename__ = "customers"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # CUST-0042
    name: Mapped[str] = mapped_column(String(300))
    gstin: Mapped[str | None] = mapped_column(String(20), unique=True)
    domain: Mapped[str | None] = mapped_column(String(120), index=True)
    phone: Mapped[str | None] = mapped_column(String(40))
    city: Mapped[str | None] = mapped_column(String(80))
    owner_user_id: Mapped[str | None] = mapped_column(ForeignKey("identity.users.id"), index=True)
    credit_hold: Mapped[bool] = mapped_column(Boolean, default=False)
    credit_override_until: Mapped[date | None] = mapped_column(Date)
    outstanding_ar: Mapped[Decimal] = mapped_column(default=Decimal("0"))
    payment_terms: Mapped[str] = mapped_column(String(100), default="30 days from invoice")
    segment: Mapped[str | None] = mapped_column(String(40))
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    credit_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # Finance maintained credit info
    credit_verified_by: Mapped[str | None] = mapped_column(String(64))
    __table_args__ = (
        UniqueConstraint("source_system", "external_ref"),
        CheckConstraint("gstin IS NULL OR gstin ~ '^[0-9]{2}[A-Z0-9]{13}$'", name="gstin_format"),
        CheckConstraint("outstanding_ar >= 0", name="outstanding_ar_non_negative"),
        CheckConstraint("data_mode IN ('live', 'simulated')", name="data_mode"),
    )


class CustomerContact(Base, Audited, Projection):
    __tablename__ = "customer_contacts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("master_data.customers.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(200), unique=True)
    phone: Mapped[str | None] = mapped_column(String(40))
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    __table_args__ = (CheckConstraint("data_mode IN ('live', 'simulated')", name="data_mode"),)


class Enquiry(Base, Audited):
    __tablename__ = "enquiries"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # ENQ-2026-000001
    status: Mapped[str] = mapped_column(String(30), default="received")
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("master_data.customers.id"), index=True)
    customer_text: Mapped[str | None] = mapped_column(String(300))
    contact_name: Mapped[str | None] = mapped_column(String(200))
    contact_email: Mapped[str | None] = mapped_column(String(200))
    owner_user_id: Mapped[str | None] = mapped_column(ForeignKey("identity.users.id"), index=True)
    source_message_id: Mapped[str | None] = mapped_column(ForeignKey("integration.mail_messages.id"), unique=True)
    thread_id: Mapped[str | None] = mapped_column(String(40))
    delivery_place: Mapped[str | None] = mapped_column(String(200))
    incoterms: Mapped[str | None] = mapped_column(String(20))
    need_by: Mapped[date | None] = mapped_column(Date)
    quote_by: Mapped[date | None] = mapped_column(Date)
    repeat_flag: Mapped[bool] = mapped_column(Boolean, default=False)
    missing_fields: Mapped[list] = mapped_column(default=list)
    conflicts: Mapped[list] = mapped_column(default=list)
    confidence: Mapped[Decimal | None] = mapped_column()
    sources: Mapped[list] = mapped_column(default=list)
    extraction: Mapped[dict] = mapped_column(default=dict)
    match_method: Mapped[str | None] = mapped_column(String(30))
    workflow_id: Mapped[str | None] = mapped_column(String(40))
    trace_id: Mapped[str | None] = mapped_column(String(40), index=True)


class EnquiryLine(Base, Audited):
    __tablename__ = "enquiry_lines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    enquiry_id: Mapped[str] = mapped_column(ForeignKey("sales.enquiries.id"), index=True)
    line_no: Mapped[int] = mapped_column(Integer)
    item_id: Mapped[str | None] = mapped_column(ForeignKey("master_data.items.id"), index=True)
    product_text: Mapped[str] = mapped_column(Text)
    specifications: Mapped[str | None] = mapped_column(Text)
    drawing_refs: Mapped[list] = mapped_column(default=list)
    qty: Mapped[Decimal | None] = mapped_column()
    uom: Mapped[str | None] = mapped_column(String(10))
    target_price: Mapped[Decimal | None] = mapped_column()  # SA-BR-07 informational only
    match_confidence: Mapped[Decimal | None] = mapped_column()
    availability: Mapped[dict] = mapped_column(default=dict)
    leadtime: Mapped[dict] = mapped_column(default=dict)
    pricing: Mapped[dict] = mapped_column(default=dict)
    supply: Mapped[dict] = mapped_column(default=dict)
    __table_args__ = (
        UniqueConstraint("enquiry_id", "line_no"),
        CheckConstraint("qty IS NULL OR qty > 0", name="qty_positive"),  # 16.3.6: > 0 or NULL (needs_info)
        CheckConstraint("target_price IS NULL OR target_price >= 0", name="target_price_non_negative"),
    )


class Opportunity(Base, Audited):
    __tablename__ = "opportunities"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # OPP-
    enquiry_id: Mapped[str] = mapped_column(ForeignKey("sales.enquiries.id"), unique=True)
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("master_data.customers.id"), index=True)
    stage: Mapped[str] = mapped_column(String(20), default="new")
    value: Mapped[Decimal | None] = mapped_column()
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    owner_user_id: Mapped[str | None] = mapped_column(String(40))
    lost_reason: Mapped[str | None] = mapped_column(String(30))
    lost_detail: Mapped[str | None] = mapped_column(Text)
    competitor: Mapped[str | None] = mapped_column(String(200))
    customer_po_ref: Mapped[str | None] = mapped_column(String(80))
    sales_order_ref: Mapped[str | None] = mapped_column(String(40))
    stage_history: Mapped[list] = mapped_column(default=list)
    __table_args__ = (
        CheckConstraint("stage IN ('new', 'qualified', 'quoted', 'negotiation', 'won', 'lost')", name="stage"),  # 16.5
        CheckConstraint("stage <> 'lost' OR lost_reason IS NOT NULL", name="lost_requires_reason"),  # SA-BR-10
        CheckConstraint("value IS NULL OR value >= 0", name="value_non_negative"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_iso"),
    )


class Quotation(Base, Audited):
    __tablename__ = "quotations"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # QUO-2026-0142
    version: Mapped[int] = mapped_column(Integer, default=1)
    enquiry_id: Mapped[str] = mapped_column(ForeignKey("sales.enquiries.id"), index=True)
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("master_data.customers.id"), index=True)
    contact_email: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(30), default="draft")
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    subtotal: Mapped[Decimal] = mapped_column(default=Decimal("0"))
    tax_total: Mapped[Decimal] = mapped_column(default=Decimal("0"))
    grand_total: Mapped[Decimal] = mapped_column(default=Decimal("0"))
    validity_days: Mapped[int] = mapped_column(Integer, default=15)
    valid_until: Mapped[date | None] = mapped_column(Date)
    payment_terms: Mapped[str | None] = mapped_column(String(200))
    delivery_terms: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)
    exclusions: Mapped[str | None] = mapped_column(Text)
    drawing_refs: Mapped[list] = mapped_column(default=list)
    gaps: Mapped[list] = mapped_column(default=list)
    partial: Mapped[bool] = mapped_column(Boolean, default=False)
    internal: Mapped[dict] = mapped_column(default=dict)  # cost, margin, policy flags - approval UI only
    policy_flags: Mapped[list] = mapped_column(default=list)
    salesperson_id: Mapped[str | None] = mapped_column(String(40))
    content_hash: Mapped[str | None] = mapped_column(String(64))
    pdf_artifact_id: Mapped[str | None] = mapped_column(ForeignKey("platform.artifacts.id"), index=True)
    approval_id: Mapped[str | None] = mapped_column(ForeignKey("governance.approvals.id"), index=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_message_id: Mapped[str | None] = mapped_column(String(250))
    workflow_id: Mapped[str | None] = mapped_column(String(40))
    revision_history: Mapped[list] = mapped_column(default=list)
    __table_args__ = (
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("subtotal >= 0 AND tax_total >= 0 AND grand_total >= 0", name="totals_non_negative"),
        CheckConstraint("scale(subtotal) <= 2 AND scale(tax_total) <= 2 AND scale(grand_total) <= 2", name="totals_scale"),
        CheckConstraint("grand_total = subtotal + tax_total", name="totals_foot"),  # PR-BR-09 / 16.6 "totals foot"
        CheckConstraint("validity_days > 0", name="validity_positive"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_iso"),
    )


class QuotationLine(Base, Audited):
    __tablename__ = "quotation_lines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    quotation_id: Mapped[str] = mapped_column(ForeignKey("sales.quotations.id"), index=True)
    line_no: Mapped[int] = mapped_column(Integer)
    item_id: Mapped[str | None] = mapped_column(ForeignKey("master_data.items.id"), index=True)
    description: Mapped[str] = mapped_column(Text)
    qty: Mapped[Decimal | None] = mapped_column()
    uom: Mapped[str | None] = mapped_column(String(10))
    unit_price: Mapped[Decimal | None] = mapped_column()
    amount: Mapped[Decimal | None] = mapped_column()
    gst_pct: Mapped[Decimal] = mapped_column(default=Decimal("18"))
    promised_date: Mapped[date | None] = mapped_column(Date)
    earliest_finish: Mapped[date | None] = mapped_column(Date)
    gap: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        UniqueConstraint("quotation_id", "line_no"),
        CheckConstraint("qty IS NULL OR qty > 0", name="qty_positive"),  # 16.3.9
        CheckConstraint("unit_price IS NULL OR (unit_price >= 0 AND scale(unit_price) <= 4)", name="unit_price"),
        CheckConstraint("amount IS NULL OR (amount >= 0 AND scale(amount) <= 2)", name="amount"),
        CheckConstraint("gst_pct >= 0 AND gst_pct <= 100", name="gst_pct_range"),
    )


class Followup(Base, Audited):
    __tablename__ = "followups"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # FUP-
    quotation_id: Mapped[str] = mapped_column(ForeignKey("sales.quotations.id"), index=True)
    quotation_version: Mapped[int] = mapped_column(Integer)
    due_date: Mapped[date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String(10))  # T+3 | T+7
    # scheduled|drafted|pending_approval|approved|changes_requested|rejected|sent|failed|cancelled|skipped
    status: Mapped[str] = mapped_column(String(20), default="scheduled")
    draft_subject: Mapped[str | None] = mapped_column(String(500))
    draft_body: Mapped[str | None] = mapped_column(Text)
    # S-2 / F-01: version of the message content; every edit of subject/body bumps it, so an approval of an older
    # version can never send newer text (the approval is bound to this version and to the SHA-256 of the message).
    content_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    owner_user_id: Mapped[str | None] = mapped_column(String(40))
    approval_id: Mapped[str | None] = mapped_column(String(40))
    __table_args__ = (UniqueConstraint("quotation_id", "quotation_version", "kind"),
                      CheckConstraint("content_version >= 1", name="content_version_positive"))
