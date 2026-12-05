"""Standalone Master Data Management (owner authorisation 05-Dec-2026; ERP integration is not applicable).

One descriptor per maintained data type over the EXISTING master tables (no duplicate structures). The same engine
serves the console and the API: list/search/filter, detail with audit history, create, edit, activate/deactivate,
CSV/XLSX export, import templates and a two-step bulk import (preview, then an explicitly confirmed, transaction-safe
commit). Every change is audited with the user and, for imports, the stored source file.

Rules:
* Records written here are application-maintained business data: data_mode='live', source_system='standalone',
  as_of = when the value was verified. Only these rows drive the agents in standalone mode (masterdata.py).
* Nothing is deleted. Records are deactivated, which keeps referenced history intact.
* An import never overwrites silently: a row whose key already exists is an error unless the user explicitly asks to
  update existing records (and holds the write permission); blank cells in an update leave the stored value unchanged.
* Any invalid row blocks the whole import (all or nothing); invalid data never becomes available for execution.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.security import has_perm
from app.core.timeutil import aware, now, today_ist
from app.models.common import touch
from app.models.master import BomLine, FxRate, Item, PriceListEntry, Routing, StockBalance
from app.models.platform import AuditLog, User
from app.models.procurement import PurchaseHistory, Supplier, SupplierItem
from app.models.sales import Customer, CustomerContact
from app.platform import audit
from app.platform.masterdata import LIVE, SOURCE

MAX_IMPORT_BYTES = 5 * 1024 * 1024
MAX_IMPORT_ROWS = 5000
PREVIEW_ROWS = 1000


@dataclass(frozen=True)
class F:
    name: str
    label: str
    kind: str = "str"  # str code email domain gstin int dec bool date datetime enum ref list currency
    required: bool = False
    max_len: int | None = None
    pattern: str | None = None
    lo: Decimal | None = None
    hi: Decimal | None = None
    lo_open: bool = False  # lo is exclusive (> lo)
    hi_open: bool = False  # hi is exclusive (< hi)
    places: int | None = None
    options: tuple[str, ...] = ()
    ref: str | None = None  # referenced type (or "users")
    default: Any = None
    readonly: bool = False  # shown, never written through this type
    generated: bool = False  # key generated on create when blank
    help: str = ""

    def meta(self) -> dict:
        return {"name": self.name, "label": self.label, "kind": self.kind, "required": self.required, "max_len": self.max_len,
                "options": list(self.options), "ref": self.ref, "readonly": self.readonly, "generated": self.generated,
                "default": self.default, "help": self.help,
                "min": str(self.lo) if self.lo is not None else None, "max": str(self.hi) if self.hi is not None else None}


@dataclass(frozen=True)
class T:
    name: str
    label: str
    group: str
    model: type
    pk: str
    key: tuple[str, ...]
    fields: tuple[F, ...]
    read_perms: tuple[str, ...]
    write_perm: str
    description: str
    search: tuple[str, ...]
    id_prefix: str | None = None
    can_create: bool = True
    history_by_pk: bool = False  # audit entity id = the bare primary key (customer/item/supplier timelines include it)
    sensitive: bool = False  # mask values in audit for users without read access
    used_by: str = ""
    columns: tuple[str, ...] = field(default=())

    def f(self, name: str) -> F:
        return next(x for x in self.fields if x.name == name)

    @property
    def writable(self) -> tuple[F, ...]:
        return tuple(x for x in self.fields if not x.readonly)


ACTIVE = F("active", "Active", "bool", default=True, help="Inactive records are kept but never used by the agents")
CODE = r"^[A-Z0-9][A-Z0-9._/-]{0,39}$"
D0, D100 = Decimal(0), Decimal(100)

TYPES: dict[str, T] = {t.name: t for t in (
    T("customers", "Customers", "Sales", Customer, "id", ("id",), (
        F("id", "Customer code", "code", max_len=40, pattern=CODE, generated=True, help="Blank on create: generated (CUST-YYYY-NNNN)"),
        F("name", "Name", required=True, max_len=300),
        F("gstin", "GSTIN", "gstin", help="15 characters, e.g. 33AAACK1234F1Z5; unique"),
        F("domain", "E-mail domain", "domain", max_len=120, help="Company e-mail domain used for matching (not a public mail domain)"),
        F("phone", "Phone", max_len=40), F("city", "City", max_len=80), F("segment", "Segment", max_len=40),
        F("payment_terms", "Payment terms", max_len=100, default="30 days from invoice"),
        F("owner_user_id", "Account owner (user id)", "ref", ref="users"),
        ACTIVE), ("sales.read",), "masterdata.customer_write",
      "Customer master used for enquiry matching, quotations and opportunities. Credit is maintained separately by Finance.",
      ("id", "name", "gstin", "domain", "city"), id_prefix="CUST", history_by_pk=True,
      used_by="AG-02 customer matching, quotations; AG-08 customer prices",
      columns=("id", "name", "gstin", "city", "segment", "owner_user_id", "active")),
    T("customer_contacts", "Customer contacts", "Sales", CustomerContact, "id", ("email",), (
        F("customer_id", "Customer code", "ref", required=True, ref="customers"),
        F("name", "Name", required=True, max_len=200), F("email", "E-mail", "email", required=True, max_len=200, help="Unique"),
        F("phone", "Phone", max_len=40), F("is_primary", "Primary contact", "bool", default=False), ACTIVE),
      ("sales.read",), "masterdata.customer_write", "Contact persons; their e-mail addresses identify the customer of an incoming enquiry.",
      ("name", "email", "customer_id"), used_by="AG-02 customer matching (contact e-mail)",
      columns=("email", "name", "customer_id", "is_primary", "active")),
    T("customer_credit", "Customer credit", "Sales", Customer, "id", ("id",), (
        F("id", "Customer code", "code", required=True, max_len=40, pattern=CODE),
        F("name", "Name", readonly=True),
        F("credit_hold", "Credit hold", "bool", help="true blocks the quotation send approval (SA-BR-04) until a Finance override"),
        F("outstanding_ar", "Outstanding receivables (INR)", "dec", lo=D0, places=2),
        F("payment_terms", "Payment terms", max_len=100),
        F("credit_verified_at", "Verified at", "datetime", readonly=True), F("credit_verified_by", "Verified by", readonly=True)),
      ("customer.ar_view",), "masterdata.credit_write",
      "Finance-maintained credit status. Saving stamps the verification; in standalone mode credit older than the policy limit blocks send approvals.",
      ("id", "name"), can_create=False, history_by_pk=True, sensitive=True,
      used_by="AG-02 commercial checks (credit hold, credit verification)",
      columns=("id", "name", "credit_hold", "outstanding_ar", "payment_terms", "credit_verified_at")),
    T("items", "Materials and items", "Materials", Item, "id", ("id",), (
        F("id", "Item code", "code", required=True, max_len=40, pattern=CODE),
        F("description", "Description", required=True, max_len=300),
        F("item_type", "Type", "enum", required=True, options=("FG", "RM", "WIP"), help="FG finished good, RM raw material, WIP"),
        F("uom", "Unit of measure", "code", required=True, max_len=10, pattern=r"^[A-Z0-9]{1,10}$"),
        F("make_or_buy", "Make or buy", "enum", options=("make", "buy"), default="make"),
        F("spec", "Specification", max_len=2000), F("drawing_ref", "Drawing reference", max_len=60),
        F("hsn", "HSN code", max_len=20), F("gst_pct", "GST %", "dec", lo=D0, hi=D100, places=2, default="18"),
        F("aliases", "Aliases (separate with ;)", "list", help="Customer wording that should match this item"), ACTIVE),
      ("sales.read", "procurement.read"), "masterdata.item_write",
      "Material and item master: finished goods matched in enquiries, raw materials bought by procurement.",
      ("id", "description", "drawing_ref", "hsn"), history_by_pk=True,
      used_by="AG-02 item matching and pricing; AG-04 requirements, RFQs and POs",
      columns=("id", "description", "item_type", "uom", "make_or_buy", "gst_pct", "active")),
    T("suppliers", "Suppliers", "Procurement", Supplier, "id", ("id",), (
        F("id", "Supplier code", "code", max_len=40, pattern=CODE, generated=True, help="Blank on create: generated (SUP-YYYY-NNNN)"),
        F("name", "Name", required=True, max_len=300), F("email", "RFQ / PO e-mail", "email", required=True, max_len=200),
        F("approved", "Approved supplier", "bool", default=False, help="Only approved suppliers receive RFQs automatically"),
        F("domain", "E-mail domain", "domain", max_len=120), F("gstin", "GSTIN", "gstin"),
        F("payment_terms_days", "Payment terms (days)", "int", lo=D0), F("advance_pct", "Advance %", "dec", lo=D0, hi=D100, places=2),
        F("city", "City", max_len=80), ACTIVE),
      ("procurement.read",), "masterdata.supplier_write", "Supplier master used for RFQs, quotation matching, selection and POs.",
      ("id", "name", "email", "gstin", "city"), id_prefix="SUP", history_by_pk=True,
      used_by="AG-04 supplier lookup, RFQs, quotation matching, POs",
      columns=("id", "name", "email", "approved", "city", "payment_terms_days", "active")),
    T("supplier_items", "Approved supplier items", "Procurement", SupplierItem, "id", ("supplier_id", "item_id"), (
        F("supplier_id", "Supplier code", "ref", required=True, ref="suppliers"), F("item_id", "Item code", "ref", required=True, ref="items"),
        F("approved_for_item", "Approved for this item", "bool", default=True),
        F("lead_time_days", "Lead time (days)", "int", lo=D0), F("moq", "Minimum order qty", "dec", lo=D0, lo_open=True, places=3),
        F("lot_size", "Lot size", "dec", lo=D0, lo_open=True, places=3), ACTIVE),
      ("procurement.read",), "masterdata.supplier_write", "Which supplier may supply which item, with lead time, MOQ and lot size.",
      ("supplier_id", "item_id"), used_by="AG-04 approved supplier list, PR quantity (MOQ/lot)",
      columns=("supplier_id", "item_id", "approved_for_item", "lead_time_days", "moq", "lot_size", "active")),
    T("purchase_prices", "Purchase price references", "Procurement", PurchaseHistory, "id", ("po_ref", "item_id"), (
        F("supplier_id", "Supplier code", "ref", required=True, ref="suppliers"), F("item_id", "Item code", "ref", required=True, ref="items"),
        F("po_ref", "PO / reference number", required=True, max_len=40), F("po_date", "PO date", "date", required=True),
        F("qty", "Quantity", "dec", required=True, lo=D0, lo_open=True, places=3),
        F("unit_price", "Unit price", "dec", required=True, lo=D0, places=4),
        F("currency", "Currency", "currency", required=True, default="INR"),
        F("due_date", "Due date", "date"), F("received_date", "Received date", "date"), ACTIVE),
      ("procurement.read",), "masterdata.purchase_price_write",
      "Past purchase prices and delivery dates: material cost basis, price benchmarks and supplier on-time delivery.",
      ("po_ref", "supplier_id", "item_id"), sensitive=True,
      used_by="AG-08 cost sheet (last purchase price); AG-04 price benchmark, supplier OTD",
      columns=("po_ref", "supplier_id", "item_id", "po_date", "qty", "unit_price", "currency", "active")),
    T("stock", "Inventory and stock availability", "Materials", StockBalance, "id", ("item_id", "plant"), (
        F("item_id", "Item code", "ref", required=True, ref="items"),
        F("plant", "Plant / store", "code", required=True, max_len=10, pattern=r"^[A-Z0-9_-]{1,10}$", default="P1"),
        F("on_hand", "On hand", "dec", required=True, lo=D0, places=3),
        F("reserved", "Reserved", "dec", lo=D0, places=3, default="0"), F("blocked", "Blocked", "dec", lo=D0, places=3, default="0"),
        F("rejected", "Rejected", "dec", lo=D0, places=3, default="0"),
        F("as_of", "Counted at", "datetime", help="When the quantities were counted (default now); stale counts give no availability"),
        ACTIVE),
      ("sales.read", "procurement.read"), "masterdata.inventory_write",
      "Stock position per item and plant (not a warehouse system). Availability = on hand - reserved - blocked - rejected.",
      ("item_id", "plant"), used_by="AG-03 availability for quotations, material shortage calculation",
      columns=("item_id", "plant", "on_hand", "reserved", "blocked", "rejected", "as_of", "active")),
    T("price_list", "Sales price list", "Sales", PriceListEntry, "id", ("item_id", "customer_id", "currency", "valid_from"), (
        F("item_id", "Item code", "ref", required=True, ref="items"),
        F("customer_id", "Customer code (blank = all customers)", "ref", ref="customers"),
        F("unit_price", "Unit price", "dec", required=True, lo=D0, places=4), F("currency", "Currency", "currency", required=True, default="INR"),
        F("valid_from", "Valid from", "date", required=True), F("valid_to", "Valid to", "date"), ACTIVE),
      ("sales.read",), "masterdata.price_write",
      "Selling prices per item (optionally per customer) with validity. Only valid, active INR entries price a quotation.",
      ("item_id", "customer_id"), sensitive=True, used_by="AG-08 suggested price for quotations",
      columns=("item_id", "customer_id", "unit_price", "currency", "valid_from", "valid_to", "active")),
    T("fx_rates", "FX rates", "Finance", FxRate, "id", ("currency", "rate_date"), (
        F("currency", "Currency", "currency", required=True), F("rate_to_inr", "Rate to INR", "dec", required=True, lo=D0, lo_open=True, places=6),
        F("rate_date", "Rate date", "date", required=True), F("source", "Source", required=True, max_len=60, help="e.g. RBI reference rate"),
        ACTIVE),
      ("sales.read", "procurement.read"), "masterdata.fx_write",
      "Dated exchange rates for foreign-currency supplier quotations (PR-BR-05). Stale rates are not used.",
      ("currency", "source"), used_by="AG-04 landed cost of non-INR quotations",
      columns=("currency", "rate_to_inr", "rate_date", "source", "active")),
    T("bom_lines", "Bills of materials", "Materials", BomLine, "id", ("parent_item_id", "component_item_id"), (
        F("parent_item_id", "Parent item (FG/WIP)", "ref", required=True, ref="items"),
        F("component_item_id", "Component item", "ref", required=True, ref="items"),
        F("usage_per_unit", "Usage per unit", "dec", required=True, lo=D0, lo_open=True, places=6),
        F("scrap_pct", "Scrap %", "dec", lo=D0, hi=D100, hi_open=True, places=2, default="0"), ACTIVE),
      ("sales.read", "procurement.read"), "masterdata.bom_write",
      "Components per finished good, used to explode a shortage into raw-material requirements and to cost material.",
      ("parent_item_id", "component_item_id"), used_by="AG-03 shortage calculation; AG-08 material cost",
      columns=("parent_item_id", "component_item_id", "usage_per_unit", "scrap_pct", "active")),
    T("routings", "Routings and standard costs", "Materials", Routing, "item_id", ("item_id",), (
        F("item_id", "Item code (make)", "ref", required=True, ref="items"),
        F("capacity_per_day", "Standard output per day", "dec", required=True, lo=D0, lo_open=True, places=3),
        F("setup_days", "Setup days", "int", lo=D0, default=1), F("queue_days", "Queue days", "int", lo=D0, default=0),
        F("machine_cost_per_unit", "Machine cost / unit", "dec", required=True, lo=D0, places=4),
        F("labour_cost_per_unit", "Labour cost / unit", "dec", required=True, lo=D0, places=4),
        F("overhead_per_unit", "Overhead / unit", "dec", required=True, lo=D0, places=4),
        F("material_cost_basis_qty", "Material basis qty (incl. loss)", "dec", lo=D0, lo_open=True, places=6), ACTIVE),
      ("sales.cost_view",), "masterdata.routing_write",
      "Standard times and conversion costs for cost sheets. Standalone mode never turns them into a committed production date.",
      ("item_id",), sensitive=True, used_by="AG-08 cost sheet; AG-03 material need-by back-scheduling",
      columns=("item_id", "capacity_per_day", "setup_days", "queue_days", "machine_cost_per_unit", "labour_cost_per_unit", "active")),
)}


# ------------------------------------------------------------------ permissions
def get_type(name: str) -> T:
    t = TYPES.get(name)
    if t is None:
        raise NotFound(f"unknown master data type {name}")
    return t


def can_read(user: User, name: str) -> bool:
    t = TYPES.get(name)
    return bool(t) and any(has_perm(user.roles, p) for p in t.read_perms + (t.write_perm,))


def can_write(user: User, name: str) -> bool:
    t = TYPES.get(name)
    return bool(t) and has_perm(user.roles, t.write_perm)


def require_read(user: User, t: T) -> None:
    if not can_read(user, t.name):
        raise Forbidden(f"no access to {t.label}", code="FORBIDDEN")


def require_write(user: User, t: T) -> None:
    if not can_write(user, t.name):
        raise Forbidden(f"permission {t.write_perm} required to change {t.label}", code="FORBIDDEN")


def describe(user: User) -> list[dict]:
    return [{"name": t.name, "label": t.label, "group": t.group, "description": t.description, "used_by": t.used_by,
             "key": list(t.key), "pk": t.pk, "can_create": t.can_create, "can_write": can_write(user, t.name),
             "columns": list(t.columns), "search": list(t.search), "fields": [f.meta() for f in t.fields]}
            for t in TYPES.values() if can_read(user, t.name)]


# ------------------------------------------------------------------ values
_TRUE, _FALSE = {"true", "yes", "y", "1", "active"}, {"false", "no", "n", "0", "inactive"}
_PUBLIC = {"gmail.com", "yahoo.com", "yahoo.co.in", "outlook.com", "hotmail.com", "rediffmail.com", "icloud.com", "proton.me"}


def _blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and v.strip() == "")


def coerce(f: F, raw: Any) -> Any:
    """Typed, normalised value or ValueError with a user-facing message. Blank -> None."""
    if _blank(raw):
        return None
    k = f.kind
    if k in {"str", "code", "email", "domain", "gstin", "currency", "ref", "enum"}:
        if isinstance(raw, float) and raw.is_integer():
            raw = int(raw)
        v = str(raw).strip()
        if k in {"code", "gstin", "currency"} or (k == "ref" and f.ref != "users"):
            v = v.upper()
        if k in {"email", "domain"}:
            v = v.lower()
        if f.max_len and len(v) > f.max_len:
            raise ValueError(f"at most {f.max_len} characters")
        if k == "email" and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
            raise ValueError("not an e-mail address")
        if k == "domain" and (not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", v) or v in _PUBLIC):
            raise ValueError("a company domain such as company.in (no @, not a public mail domain)")
        if k == "gstin" and not re.fullmatch(r"[0-9]{2}[A-Z0-9]{13}", v):
            raise ValueError("GSTIN must be 2 digits followed by 13 letters or digits")
        if k == "currency" and not re.fullmatch(r"[A-Z]{3}", v):
            raise ValueError("ISO currency code, e.g. INR or USD")
        if k == "enum" and v not in f.options:
            low = {o.lower(): o for o in f.options}
            if v.lower() not in low:
                raise ValueError(f"one of {', '.join(f.options)}")
            v = low[v.lower()]
        if f.pattern and not re.fullmatch(f.pattern, v):
            raise ValueError("invalid format (letters, digits and . _ / - only)" if k == "code" else "invalid format")
        return v
    if k == "bool":
        if isinstance(raw, bool):
            return raw
        s = str(raw).strip().lower()
        if s in _TRUE:
            return True
        if s in _FALSE:
            return False
        raise ValueError("true or false")
    if k in {"int", "dec"}:
        if isinstance(raw, bool):
            raise ValueError("a number")
        try:
            d = Decimal(str(raw).strip().replace(",", "")) if not isinstance(raw, (int, Decimal)) else Decimal(raw)
        except (InvalidOperation, ValueError):
            raise ValueError("a number") from None
        if not d.is_finite():
            raise ValueError("a number")
        if k == "int":
            if d != d.to_integral_value():
                raise ValueError("a whole number")
            d = d.to_integral_value()
        if f.places is not None and -d.as_tuple().exponent > f.places:
            raise ValueError(f"at most {f.places} decimal places")
        if f.lo is not None and (d <= f.lo if f.lo_open else d < f.lo):
            raise ValueError(f"must be {'greater than' if f.lo_open else 'at least'} {f.lo}")
        if f.hi is not None and (d >= f.hi if f.hi_open else d > f.hi):
            raise ValueError(f"must be {'less than' if f.hi_open else 'at most'} {f.hi}")
        return int(d) if k == "int" else d
    if k == "date":
        if isinstance(raw, datetime):
            return raw.date()
        if isinstance(raw, date):
            return raw
        try:
            return date.fromisoformat(str(raw).strip()[:10])
        except ValueError:
            raise ValueError("a date as YYYY-MM-DD") from None
    if k == "datetime":
        if isinstance(raw, datetime):
            v = raw
        else:
            try:
                v = datetime.fromisoformat(str(raw).strip().replace("Z", "+00:00"))
            except ValueError:
                raise ValueError("a date-time as YYYY-MM-DDTHH:MM (IST if no zone)") from None
        if v.tzinfo is None:
            from app.core.timeutil import IST

            v = v.replace(tzinfo=IST)
        return v
    if k == "list":
        items = raw if isinstance(raw, list) else str(raw).split(";")
        return [str(x).strip() for x in items if str(x).strip()]
    raise ValueError(f"unsupported field type {k}")


def _json(v: Any) -> Any:
    if isinstance(v, Decimal):
        return format(v.normalize() if v == v.to_integral_value() else v, "f")
    if isinstance(v, datetime):
        return aware(v).isoformat()
    if isinstance(v, date):
        return v.isoformat()
    return v


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, Decimal) or isinstance(b, Decimal):
        try:
            return Decimal(str(a)) == Decimal(str(b))
        except (InvalidOperation, ValueError, TypeError):
            return False
    if isinstance(a, datetime) and isinstance(b, datetime):
        return aware(a) == aware(b)
    return a == b


def serialize(t: T, row: Any) -> dict:
    out = {"_pk": str(getattr(row, t.pk)), "_row_version": getattr(row, "row_version", None),
           "_data_mode": getattr(row, "data_mode", None), "_source_system": getattr(row, "source_system", None),
           "_as_of": _json(getattr(row, "as_of", None)), "_updated_at": _json(getattr(row, "updated_at", None)),
           "_updated_by": getattr(row, "updated_by", None)}
    for f in t.fields:
        out[f.name] = _json(getattr(row, f.name, None))
    if "active" not in out:
        out["active"] = bool(getattr(row, "active", True))
    return out


def entity_id(t: T, pk: Any) -> str:
    return str(pk) if t.history_by_pk else f"{t.name}:{pk}"[:40]


# ------------------------------------------------------------------ lookups and validation
REF_MODELS = {"customers": Customer, "items": Item, "suppliers": Supplier, "users": User}


def _norm_name(s: str) -> str:
    s = re.sub(r"\b(pvt|private|ltd|limited|llp|inc|co|company)\b\.?", " ", (s or "").lower())
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def find_by_key(db: Session, t: T, vals: dict) -> Any:
    if any(vals.get(k) is None for k in t.key if k != "customer_id"):
        return None
    if t.key == (t.pk,):
        return db.get(t.model, vals[t.pk])
    q = select(t.model)
    for k in t.key:
        col = getattr(t.model, k)
        q = q.where(col.is_(None) if vals.get(k) is None else col == vals[k])
    return db.execute(q).scalars().first()


def validate(db: Session, t: T, vals: dict, existing: Any) -> list[str]:
    """Business validation of the merged record (stored values overlaid with the change). Empty list = valid."""
    errs: list[str] = []

    def val(name: str) -> Any:
        if name in vals:
            return vals[name]
        return getattr(existing, name, None) if existing is not None else None

    for f in t.writable:
        if f.required and val(f.name) is None and not (f.generated and existing is None):
            errs.append(f"{f.label} ({f.name}) is required")
    for f in t.writable:
        v = vals.get(f.name)
        if f.kind == "ref" and v is not None:
            target = db.get(REF_MODELS[f.ref], v)
            if target is None:
                errs.append(f"{f.name}: {v} does not exist")
            elif f.ref != "users" and not getattr(target, "active", True):
                errs.append(f"{f.name}: {v} is inactive")
            elif f.ref == "users" and not target.active:
                errs.append(f"{f.name}: user {v} is inactive")
    pk_val = getattr(existing, t.pk, None) if existing is not None else vals.get(t.pk)

    def others(q):  # same query excluding this record
        if pk_val is not None:
            q = q.where(getattr(t.model, t.pk) != pk_val)
        return db.execute(q).scalars().first()

    m = t.model
    if t.name in {"customers", "suppliers"}:
        g = val("gstin")
        if g and others(select(m).where(m.gstin == g)) is not None:
            errs.append(f"duplicate: GSTIN {g} already belongs to {others(select(m).where(m.gstin == g)).id}")
        nm = _norm_name(val("name") or "")
        if nm:
            for o in db.execute(select(m).where(func.lower(m.name).like(f"%{nm.split()[0]}%") if nm.split() else m.name.is_not(None))).scalars():
                if o is not existing and getattr(o, t.pk) != pk_val and _norm_name(o.name) == nm:
                    errs.append(f"duplicate: a record named like this already exists ({o.id} {o.name})")
                    break
        if t.name == "suppliers" and val("email"):
            o = others(select(m).where(func.lower(m.email) == val("email")))
            if o is not None:
                errs.append(f"duplicate: e-mail {val('email')} already belongs to supplier {o.id}")
    if t.name == "customer_contacts" and existing is None and vals.get("email"):
        if db.execute(select(m).where(m.email == vals["email"])).scalars().first() is not None:
            errs.append(f"duplicate: contact e-mail {vals['email']} exists")
    if t.name == "items":
        nd = _norm_name(val("description") or "")
        for o in db.execute(select(m).where(func.lower(m.description) == (val("description") or "").lower())).scalars():
            if o.id != pk_val and _norm_name(o.description) == nd:
                errs.append(f"duplicate: item {o.id} has the same description")
                break
    if t.name == "stock":
        on, rs, bl, rj = (val("on_hand"), val("reserved") or D0, val("blocked") or D0, val("rejected") or D0)
        if on is not None and rs + bl + rj > on:
            errs.append("reserved + blocked + rejected exceed on hand")
        a = vals.get("as_of")
        if a is not None and aware(a) > now():
            errs.append("as_of (counted at) cannot be in the future")
    if t.name == "price_list":
        vf, vt = val("valid_from"), val("valid_to")
        if vf and vt and vt < vf:
            errs.append("valid_to is before valid_from")
        if val("currency") and val("currency") != "INR":
            errs.append("quotations are in INR: only INR price-list entries are supported")
        if val("item_id") and vf and (val("active") is not False):
            q = select(m).where(m.item_id == val("item_id"), m.currency == (val("currency") or "INR"), m.active.is_(True),
                                m.customer_id.is_(None) if val("customer_id") is None else m.customer_id == val("customer_id"))
            for o in db.execute(q).scalars():
                if o.id == pk_val:
                    continue
                if (o.valid_to is None or o.valid_to >= vf) and (vt is None or vt >= o.valid_from):
                    errs.append(f"validity overlaps price entry #{o.id} ({o.valid_from}..{o.valid_to or 'open'})")
                    break
    if t.name == "fx_rates":
        if val("currency") == "INR":
            errs.append("INR needs no rate")
        if val("rate_date") and val("rate_date") > today_ist():
            errs.append("rate_date cannot be in the future")
    if t.name == "purchase_prices":
        pdt, rd, dd = val("po_date"), val("received_date"), val("due_date")
        if pdt and pdt > today_ist():
            errs.append("po_date cannot be in the future")
        if rd and pdt and rd < pdt:
            errs.append("received_date is before po_date")
        if rd and rd > today_ist():
            errs.append("received_date cannot be in the future")
        if dd and pdt and dd < pdt:
            errs.append("due_date is before po_date")
    if t.name == "bom_lines":
        p, c = val("parent_item_id"), val("component_item_id")
        if p and c and p == c:
            errs.append("an item cannot be its own component")
        pi = db.get(Item, p) if p else None
        if pi is not None and pi.item_type not in {"FG", "WIP"}:
            errs.append(f"parent {p} must be a finished good or WIP")
    if t.name == "routings":
        it = db.get(Item, val("item_id")) if val("item_id") else None
        if it is not None and it.make_or_buy != "make":
            errs.append(f"{it.id} is a bought item: routings are for made items")
    return errs


def _new_pk(db: Session, t: T, vals: dict) -> Any:
    if t.pk in vals and vals[t.pk] is not None:
        return vals[t.pk]
    if t.id_prefix:
        from app.platform.ids import next_id

        return next_id(db, t.id_prefix)
    return None


def write(db: Session, t: T, existing: Any, vals: dict, user_id: str, *, source: str, reason: str | None = None) -> tuple[Any, dict]:
    """Create or update one record (already validated). Returns (row, changes). Audited."""
    changes: dict[str, list] = {}
    if existing is None:
        if not t.can_create:
            raise Invalid(f"{t.label}: records cannot be created here (update existing customers)")
        row = t.model()
        pk = _new_pk(db, t, vals)
        if pk is not None:
            setattr(row, t.pk, pk)
        for f in t.writable:
            v = vals.get(f.name, None)
            if v is None and f.default is not None:
                v = coerce(f, f.default)
            if f.name == t.pk and pk is not None:
                v = pk
            if f.name == "as_of" and v is None:
                continue
            if v is not None or f.name in vals:
                setattr(row, f.name, v)
                changes[f.name] = [None, _json(v)]
        row.created_by = row.updated_by = user_id
        db.add(row)
        action = "masterdata.created"
    else:
        row = existing
        for f in t.writable:
            if f.name not in vals or f.name == t.pk:
                continue
            old, new = getattr(row, f.name), vals[f.name]
            if not _same(old, new):
                setattr(row, f.name, new)
                changes[f.name] = [_json(old), _json(new)]
        if not changes and t.name != "customer_credit":
            return row, {}
        touch(row, user_id)
        action = "masterdata.updated"
    row.data_mode, row.source_system = LIVE, SOURCE
    if not (t.name == "stock" and vals.get("as_of") is not None):
        row.as_of = now()
    if t.name == "customer_credit":
        row.credit_verified_at, row.credit_verified_by = now(), user_id
        changes["credit_verified_at"] = [None, _json(row.credit_verified_at)]
    db.flush()
    pk = getattr(row, t.pk)
    details = {"type": t.name, "changes": changes, "source": source}
    if reason:
        details["reason"] = reason
    audit.record(db, user_id, action, f"md:{t.name}", entity_id(t, pk), details)
    return row, changes


def set_active(db: Session, t: T, row: Any, active: bool, user_id: str, reason: str) -> None:
    if len((reason or "").strip()) < 5:
        raise Invalid("a reason of at least 5 characters is required", code="REASON_REQUIRED")
    if not hasattr(row, "active"):
        raise Invalid(f"{t.label} has no status")
    if bool(row.active) == active:
        return
    row.active = active
    touch(row, user_id)
    db.flush()
    audit.record(db, user_id, "masterdata.activated" if active else "masterdata.deactivated", f"md:{t.name}",
                 entity_id(t, getattr(row, t.pk)), {"type": t.name, "reason": reason.strip(), "changes": {"active": [not active, active]}})


def references(db: Session, t: T, row: Any) -> dict[str, int]:
    """How much business data refers to this record (deactivation keeps it; nothing is ever deleted)."""
    from app.models.procurement import PoLine, PurchaseOrder, Rfq, SupplierQuotation
    from app.models.sales import Enquiry, Quotation, QuotationLine

    pk = getattr(row, t.pk)
    cnt = lambda q: db.execute(select(func.count()).select_from(q.subquery())).scalar()  # noqa: E731
    if t.name in {"customers", "customer_credit"}:
        return {"enquiries": cnt(select(Enquiry.id).where(Enquiry.customer_id == pk)),
                "quotations": cnt(select(Quotation.id).where(Quotation.customer_id == pk)),
                "contacts": cnt(select(CustomerContact.id).where(CustomerContact.customer_id == pk)),
                "price_list": cnt(select(PriceListEntry.id).where(PriceListEntry.customer_id == pk))}
    if t.name == "items":
        return {"quotation_lines": cnt(select(QuotationLine.id).where(QuotationLine.item_id == pk)),
                "rfqs": cnt(select(Rfq.id).where(Rfq.item_id == pk)), "po_lines": cnt(select(PoLine.id).where(PoLine.item_id == pk)),
                "bom_lines": cnt(select(BomLine.id).where(or_(BomLine.parent_item_id == pk, BomLine.component_item_id == pk))),
                "stock": cnt(select(StockBalance.id).where(StockBalance.item_id == pk)),
                "price_list": cnt(select(PriceListEntry.id).where(PriceListEntry.item_id == pk))}
    if t.name == "suppliers":
        return {"supplier_items": cnt(select(SupplierItem.id).where(SupplierItem.supplier_id == pk)),
                "supplier_quotations": cnt(select(SupplierQuotation.id).where(SupplierQuotation.supplier_id == pk)),
                "purchase_orders": cnt(select(PurchaseOrder.id).where(PurchaseOrder.supplier_id == pk)),
                "purchase_prices": cnt(select(PurchaseHistory.id).where(PurchaseHistory.supplier_id == pk))}
    return {}


def history(db: Session, t: T, row: Any) -> list[dict]:
    eid = entity_id(t, getattr(row, t.pk))
    q = select(AuditLog).where(AuditLog.entity_id == eid).order_by(AuditLog.id.desc()).limit(200)
    out = []
    for a in db.execute(q).scalars():
        if t.name in {"customers", "customer_credit"} and a.entity_type not in {"md:customers", "md:customer_credit"}:
            continue
        out.append({"id": a.id, "ts": _json(a.ts), "actor": a.actor, "action": a.action, "entity_type": a.entity_type,
                    "details": a.details})
    return out


def mask_audit_details(user: User, item: dict) -> dict:
    """Audit entries of sensitive master data show values only to users who may read that data type."""
    et = item.get("entity_type") or ""
    if not et.startswith("md:"):
        return item
    t = TYPES.get(et[3:])
    if t and t.sensitive and not can_read(user, t.name) and isinstance(item.get("details"), dict):
        d = dict(item["details"])
        if isinstance(d.get("changes"), dict):
            d["changes"] = {k: ["***", "***"] for k in d["changes"]}
        item = {**item, "details": d, "masked": True}
    return item


# ------------------------------------------------------------------ list
def list_rows(db: Session, t: T, *, q: str | None = None, active: str = "all", filters: dict | None = None,
              limit: int = 2000) -> dict:
    stmt = select(t.model)
    if q:
        like = f"%{q.strip().lower()}%"
        stmt = stmt.where(or_(*[func.lower(getattr(t.model, c)).like(like) for c in t.search]))
    if active in {"true", "false"} and hasattr(t.model, "active"):
        stmt = stmt.where(t.model.active.is_(active == "true"))
    for k, v in (filters or {}).items():
        f = next((x for x in t.fields if x.name == k), None)
        if f is None or v in (None, ""):
            continue
        stmt = stmt.where(getattr(t.model, k) == coerce(f, v))
    stmt = stmt.order_by(getattr(t.model, t.pk)).limit(limit)
    items = [serialize(t, r) for r in db.execute(stmt).scalars()]
    return {"type": t.name, "items": items, "total": len(items)}


# ------------------------------------------------------------------ files
def _cell(v: Any) -> Any:
    """Export value; strings that a spreadsheet would run as a formula are prefixed with ' (CSV/formula injection)."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, list):
        v = "; ".join(v)
    v = _json(v)
    if isinstance(v, str) and v[:1] in {"=", "+", "-", "@", "\t", "\r"}:
        return "'" + v
    return "" if v is None else v


def export(db: Session, t: T, fmt: str) -> tuple[bytes, str, str]:
    heads = [f.name for f in t.fields]
    data = [[_cell(getattr(r, h, None)) for h in heads] for r in db.execute(select(t.model).order_by(getattr(t.model, t.pk))).scalars()]
    stamp = now().strftime("%Y%m%d-%H%M")
    return _write(heads, data, fmt, sheet=t.label[:31]) + (f"{t.name}-{stamp}.{fmt}",)


def template(t: T, fmt: str) -> tuple[bytes, str, str]:
    heads = [f.name for f in t.writable]
    if fmt == "csv":
        return _write(heads, [], "csv") + (f"{t.name}-template.csv",)
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Template"
    ws.append(heads)
    for c in ws[1]:
        c.font = Font(bold=True)
    ws.freeze_panes = "A2"
    info = wb.create_sheet("Fields")
    info.append(["field", "label", "required", "format", "allowed values", "notes"])
    for c in info[1]:
        c.font = Font(bold=True)
    fmt_of = {"str": "text", "code": "code (letters, digits . _ / -)", "email": "e-mail", "domain": "domain", "gstin": "GSTIN",
              "int": "whole number", "dec": "number", "bool": "true / false", "date": "YYYY-MM-DD", "datetime": "YYYY-MM-DDTHH:MM (IST)",
              "enum": "one of the allowed values", "ref": "code of an existing record", "list": "values separated by ;",
              "currency": "ISO code, e.g. INR"}
    for f in t.writable:
        rng = []
        if f.lo is not None:
            rng.append(f"{'>' if f.lo_open else '>='} {f.lo}")
        if f.hi is not None:
            rng.append(f"{'<' if f.hi_open else '<='} {f.hi}")
        info.append([f.name, f.label, "yes" if f.required else ("blank = generated" if f.generated else "no"),
                     fmt_of.get(f.kind, f.kind) + (f" ({', '.join(rng)})" if rng else ""), ", ".join(f.options) or (f"{f.ref} code" if f.ref else ""),
                     f.help + (f" Default: {f.default}." if f.default is not None else "")])
    info.append([])
    info.append(["Rules: one record per row; the header row must keep these field names. Key: " + ", ".join(t.key) + ". "
                 "A row whose key exists is refused unless 'update existing records' is confirmed; blank cells then keep the "
                 "stored value. Any invalid row stops the whole import. Do not import test or sample data."])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", f"{t.name}-template.xlsx"


def _write(heads: list[str], data: list[list], fmt: str, sheet: str = "Data") -> tuple[bytes, str]:
    if fmt == "csv":
        s = io.StringIO()
        w = csv.writer(s)
        w.writerow(heads)
        w.writerows(data)
        return ("﻿" + s.getvalue()).encode("utf-8"), "text/csv; charset=utf-8"
    if fmt != "xlsx":
        raise Invalid("format must be csv or xlsx")
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = sheet.replace("/", " ")
    ws.append(heads)
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in data:
        ws.append(r)
    ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def parse(t: T, filename: str, data: bytes, mapping: dict[str, str] | None = None) -> tuple[list[tuple[int, dict]], list[str]]:
    """Rows as (row number, {field: raw}) plus header errors. CSV (UTF-8) or XLSX (first sheet)."""
    if len(data) > MAX_IMPORT_BYTES:
        raise Invalid(f"file larger than {MAX_IMPORT_BYTES // (1024 * 1024)} MB")
    name = (filename or "").lower()
    if name.endswith(".csv"):
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise Invalid("CSV must be UTF-8 encoded") from None
        table = list(csv.reader(io.StringIO(text)))
    elif name.endswith(".xlsx"):
        from openpyxl import load_workbook

        try:
            wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception:  # noqa: BLE001
            raise Invalid("not a readable .xlsx workbook") from None
        ws = wb.worksheets[0]
        table = [list(r) for r in ws.iter_rows(values_only=True)]
        wb.close()
    else:
        raise Invalid("upload a .csv or .xlsx file (use the template)")
    table = [r for r in table if any(not _blank(c) for c in r)]
    if not table:
        raise Invalid("the file has no header row")
    if len(table) - 1 > MAX_IMPORT_ROWS:
        raise Invalid(f"at most {MAX_IMPORT_ROWS} rows per import")
    norm = lambda s: re.sub(r"[^a-z0-9]+", "_", str(s or "").strip().lower()).strip("_")  # noqa: E731
    by_name = {}
    for f in t.writable:
        by_name[norm(f.name)] = f.name
        by_name[norm(f.label)] = f.name
    readonly = {norm(f.name) for f in t.fields if f.readonly} | {norm(f.label) for f in t.fields if f.readonly}
    mapping = {norm(k): v for k, v in (mapping or {}).items()}
    if any(v not in {f.name for f in t.writable} for v in mapping.values()):
        raise Invalid(f"mapping targets must be fields of {t.label}: {', '.join(f.name for f in t.writable)}")
    header_errors, cols = [], []
    for h in table[0]:
        target = mapping.get(norm(h)) or by_name.get(norm(h))
        if target is None and norm(h) in readonly:  # exported read-only columns (e.g. verification stamps) are ignored
            cols.append(None)
            continue
        if target is None and not _blank(h):
            header_errors.append(f"unknown column '{h}' (template columns: {', '.join(f.name for f in t.writable)})")
        cols.append(target)
    present = {c for c in cols if c}
    dup = sorted({c for c in cols if c and cols.count(c) > 1})
    if dup:
        header_errors.append(f"columns given twice: {', '.join(dup)}")
    missing_key = [k for k in t.key if k not in present and not (k == "customer_id") and not t.f(k).generated]
    if missing_key:
        header_errors.append(f"missing key column(s): {', '.join(missing_key)}")
    rows = []
    for i, r in enumerate(table[1:], start=2):
        rows.append((i, {c: v for c, v in zip(cols, r) if c}))
    return rows, header_errors


def plan(db: Session, t: T, rows: list[tuple[int, dict]], update_existing: bool) -> list[dict]:
    """Per row: action create|update|unchanged|error with errors and field changes. Read-only."""
    out, seen = [], {}
    for n, raw in rows:
        errs, vals = [], {}
        for name, v in raw.items():
            f = t.f(name)
            try:
                c = coerce(f, v)
            except ValueError as e:
                errs.append(f"{name}: {e}")
                continue
            if c is not None:
                vals[name] = c
        key = {k: vals.get(k) for k in t.key}
        rec = {"row": n, "key": {k: _json(v) for k, v in key.items()}, "errors": errs, "changes": {}}
        sig = json.dumps(rec["key"], sort_keys=True, default=str)
        if any(v is not None for v in key.values()):
            if sig in seen:
                errs.append(f"duplicate of row {seen[sig]} in this file")
            seen.setdefault(sig, n)
        existing = None if errs else find_by_key(db, t, vals)
        if not errs and existing is None and not t.can_create:
            errs.append(f"{t.label}: no existing record with this key (this type updates existing records only)")
        if not errs:
            if existing is not None:
                if not update_existing:
                    errs.append("a record with this key exists: confirm 'update existing records' to change it")
                else:
                    changes = {k: [_json(getattr(existing, k)), _json(v)] for k, v in vals.items()
                               if k != t.pk and k in {f.name for f in t.writable} and not _same(getattr(existing, k), v)}
                    rec["changes"] = changes
            if not errs:
                errs += validate(db, t, vals, existing)
        rec["action"] = "error" if errs else ("create" if existing is None else ("update" if rec["changes"] or t.name == "customer_credit" else "unchanged"))
        rec["_vals"], rec["_existing"] = vals, existing
        out.append(rec)
    return out


def preview(db: Session, t: T, filename: str, data: bytes, *, update_existing: bool, mapping: dict | None = None) -> dict:
    rows, header_errors = parse(t, filename, data, mapping)
    planned = [] if header_errors else plan(db, t, rows, update_existing)
    summary = {a: sum(1 for r in planned if r["action"] == a) for a in ("create", "update", "unchanged", "error")}
    public = [{k: v for k, v in r.items() if not k.startswith("_")} for r in planned]
    return {"type": t.name, "filename": filename, "sha256": hashlib.sha256(data).hexdigest(), "rows_total": len(rows),
            "header_errors": header_errors, "summary": summary, "rows": public[:PREVIEW_ROWS], "truncated": len(public) > PREVIEW_ROWS,
            "update_existing": update_existing,
            "can_commit": not header_errors and summary["error"] == 0 and (summary["create"] + summary["update"]) > 0}


def commit(db: Session, t: T, filename: str, data: bytes, user: User, *, update_existing: bool, expected_sha256: str,
           mapping: dict | None = None) -> dict:
    """All-or-nothing import after an explicit confirmation. The caller's transaction commits once at the end."""
    sha = hashlib.sha256(data).hexdigest()
    if sha != (expected_sha256 or "").lower():
        raise Conflict("the file differs from the previewed file: preview it again", code="IMPORT_FILE_CHANGED")
    rows, header_errors = parse(t, filename, data, mapping)
    planned = [] if header_errors else plan(db, t, rows, update_existing)
    bad = [r for r in planned if r["action"] == "error"]
    if header_errors or bad:
        raise Conflict("import refused: fix every error and preview again", code="IMPORT_INVALID",
                       extra={"header_errors": header_errors, "rows": [{k: v for k, v in r.items() if not k.startswith("_")} for r in bad[:200]]})
    from app.platform import artifacts

    art = artifacts.put(db, data, kind="master_data_import", filename=filename[:200] or f"{t.name}.csv",
                        content_type="text/csv" if filename.lower().endswith(".csv") else
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        entity_type="master_data", entity_id=t.name, classification="internal")
    created = updated = 0
    for r in planned:
        if r["action"] == "unchanged":
            continue
        write(db, t, r["_existing"], r["_vals"], user.id, source=f"import:{art.id} row {r['row']}")
        created += r["action"] == "create"
        updated += r["action"] == "update"
    summary = {"created": created, "updated": updated, "unchanged": sum(1 for r in planned if r["action"] == "unchanged"),
               "rows": len(planned)}
    audit.record(db, user.id, "masterdata.import", f"md:{t.name}", art.id,
                 {"type": t.name, "filename": filename, "sha256": sha, "artifact_id": art.id, "update_existing": update_existing, **summary})
    return {"type": t.name, "artifact_id": art.id, "sha256": sha, **summary}
