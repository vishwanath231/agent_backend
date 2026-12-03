"""Pydantic v2 validation and response schemas for the database entities (docs/database/data-dictionary.md).

Conventions
* `*Create` / `*Update` validate input before it reaches the ORM (money/quantities as Decimal, never float; ISO
  currency; IDs follow PREFIX-YYYY-NNNN where the database generates them, so Create schemas do not accept `id`).
* `*Read` is the list/summary shape, `*Detail` the full record. Both are built from ORM objects (from_attributes).
* Decimal values serialise as strings (exact, no binary floating point in JSON).
* Cost and margin are masked on the server: `QuotationDetail.for_user(...)` and `SnapshotRead.for_user(...)` drop
  internal cost/margin unless the caller holds `sales.cost_view` (OQ-29). The client never receives them to hide.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer

Money = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=2), PlainSerializer(str, return_type=str)]
UnitPrice = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=4), PlainSerializer(str, return_type=str)]
Qty = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=3), PlainSerializer(str, return_type=str)]
Num = Annotated[Decimal, PlainSerializer(str, return_type=str)]  # read side: whatever scale is stored
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
Gstin = Annotated[str, Field(pattern=r"^[0-9]{2}[A-Z0-9]{13}$")]
DataMode = Literal["live", "simulated"]

class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class _Versioned(_Out):
    row_version: int
    created_at: datetime
    updated_at: datetime


# ------------------------------------------------------------------ master data (read projections)
class ItemRead(_Out):
    id: str
    description: str
    item_type: Literal["FG", "RM", "WIP"]
    uom: str
    make_or_buy: Literal["make", "buy"]
    gst_pct: Num
    active: bool
    data_mode: DataMode
    source_system: str
    as_of: datetime


class CustomerRead(_Out):
    id: str
    name: str
    gstin: str | None = None
    city: str | None = None
    segment: str | None = None
    owner_user_id: str | None = None
    credit_hold: bool
    data_mode: DataMode


class CustomerDetail(CustomerRead, _Versioned):
    domain: str | None = None
    phone: str | None = None
    payment_terms: str | None = None
    outstanding_ar: Num | None = None
    source_system: str
    external_ref: str | None = None
    as_of: datetime


class SupplierRead(_Out):
    id: str
    name: str
    approved: bool
    city: str | None = None
    payment_terms_days: int | None = None
    advance_pct: Num | None = None
    data_mode: DataMode


class StockBalanceRead(_Out):
    item_id: str
    plant: str
    on_hand: Num
    reserved: Num
    blocked: Num
    rejected: Num
    as_of: datetime
    data_mode: DataMode


# ------------------------------------------------------------------ sales (AG-02)
class EnquiryLineIn(_In):
    line_no: int = Field(ge=1)
    qty: Qty | None = None
    uom: str | None = Field(None, max_length=10)
    target_price: UnitPrice | None = None


class EnquiryUpdate(_In):
    """PATCH /sales/enquiries/{id} (with If-Match). Only human-correctable fields; status is workflow-owned."""
    customer_id: str | None = None
    need_by: date | None = None
    quote_by: date | None = None
    lines: list[EnquiryLineIn] = Field(default_factory=list)


class EnquiryRead(_Out):
    id: str
    status: str
    customer_id: str | None = None
    need_by: date | None = None
    quote_by: date | None = None
    owner_user_id: str | None = None
    created_at: datetime


class QuotationLineIn(_In):
    line_no: int = Field(ge=1)
    unit_price: UnitPrice | None = None
    qty: Qty | None = None
    promised_date: date | None = None


class QuotationUpdate(_In):
    """PATCH /sales/quotations/{id}: any accepted change creates a new content hash and supersedes the pending
    approval (approvals.create cancels it). Totals are never accepted from the client; code recomputes them."""
    lines: list[QuotationLineIn] = Field(default_factory=list)
    payment_terms: str | None = Field(None, max_length=200)
    delivery_terms: str | None = Field(None, max_length=200)
    validity_days: int | None = Field(None, gt=0, le=365)
    notes: str | None = Field(None, max_length=2000)


class QuotationLineRead(_Out):
    line_no: int
    item_id: str | None = None
    description: str | None = None
    qty: Num | None = None
    uom: str | None = None
    unit_price: Num | None = None
    amount: Num | None = None
    gst_pct: Num | None = None
    promised_date: date | None = None


class QuotationRead(_Versioned):
    id: str
    version: int
    enquiry_id: str
    customer_id: str | None = None
    status: str
    currency: Currency
    subtotal: Num
    tax_total: Num
    grand_total: Num
    approval_id: str | None = None
    salesperson_id: str | None = None


class QuotationDetail(QuotationRead):
    valid_until: date | None = None
    payment_terms: str | None = None
    delivery_terms: str | None = None
    gaps: list[Any] = Field(default_factory=list)
    lines: list[QuotationLineRead] = Field(default_factory=list)
    internal: dict[str, Any] | None = None  # present only for sales.cost_view holders

    @classmethod
    def for_user(cls, q: Any, lines: list[Any], *, can_view_cost: bool) -> QuotationDetail:
        out = cls.model_validate(q, from_attributes=True).model_copy(
            update={"lines": [QuotationLineRead.model_validate(x) for x in lines]})
        return out.model_copy(update={"internal": dict(q.internal or {}) if can_view_cost else None})


# ------------------------------------------------------------------ procurement (AG-04)
class RequirementRead(_Versioned):
    id: str
    shortage_id: str | None = None
    item_id: str | None = None
    plant: str
    qty: Num | None = None
    uom: str | None = None
    need_by: date | None = None
    demand_ref: str | None = None
    demand_type: Literal["provisional", "confirmed"]
    status: Literal["open", "converted", "cancelled"]
    pr_id: str | None = None


class PurchaseRequisitionCreate(_In):
    """Manual PR (16.3.19): AG-03 shortages arrive as events; a person may also raise one."""
    item_id: str = Field(max_length=40)
    qty: Qty
    uom: str = Field(max_length=10)
    need_by: date
    plant: str = Field("P1", max_length=10)
    reason: str = Field(min_length=3, max_length=500)


class PurchaseRequisitionRead(_Versioned):
    id: str
    status: str
    source: str
    requirement_id: str | None = None
    shortage_id: str | None = None
    demand_ref: str | None = None
    demand_status: str
    plant: str


class PurchaseOrderRead(_Versioned):
    id: str
    version: int
    supplier_id: str
    status: str
    currency: Currency
    subtotal: Num
    freight: Num
    tax_total: Num
    grand_total: Num
    approval_id: str | None = None
    eta: date | None = None


# ------------------------------------------------------------------ governance
class ApprovalRead(_Versioned):
    id: str
    action: str
    status: Literal["pending", "approved", "rejected", "changes_requested", "expired", "cancelled"]
    band: str | None = None
    amount: Num | None = None
    artifact_type: str
    artifact_id: str
    artifact_version: int
    artifact_hash: str = Field(min_length=64, max_length=64)
    snapshot_id: int | None = None
    requested_by: str
    expires_at: datetime | None = None


class ApprovalDecisionIn(_In):
    decision: Literal["approve", "reject", "request_changes"]
    artifact_hash: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")  # what the approver saw
    reason: str | None = Field(None, max_length=1000)  # required for reject (enforced by approvals.decide)


class SnapshotRead(_Out):
    id: int
    artifact_type: str
    artifact_id: str
    artifact_version: int
    content_hash: str
    payload: dict[str, Any]
    created_at: datetime
    created_by: str
    masked: bool = False

    @classmethod
    def for_user(cls, snap: Any, *, can_view_cost: bool) -> SnapshotRead:
        out = cls.model_validate(snap)
        if can_view_cost or snap.artifact_type != "quotation":
            return out
        payload = {k: v for k, v in out.payload.items() if k != "internal_price_basis"}  # cost basis is internal
        return out.model_copy(update={"payload": payload, "masked": True})
