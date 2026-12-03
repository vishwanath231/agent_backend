"""Seed data, split by purpose (docs/database/seed-guide.md). Every function is idempotent: each row is inserted only
if its natural key is absent, existing rows are never overwritten, and nothing is deleted.

* seed_system(db) - reference configuration every environment needs (approval/business policies, P-04 defaults).
* seed_demo(db)   - development/demo only: demo users and the Chapter 13 fixture masters (customers, items, stock,
                    BOM, routings, price list, suppliers, purchase history, quality incidents) plus ID floors.
                    All rows are fixture projections (data_mode='simulated', source_system='fixture'). Refused in
                    production. The automated tests load this same dataset.

Demo user passwords are never hardcoded: DEMO_PASSWORD from the environment, or a random password
written once to DATA_DIR/demo-credentials.txt (git-ignored).
"""
from __future__ import annotations

import secrets
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.core.config import get_settings as _settings
from app.models.master import BomLine, FxRate, Item, PriceListEntry, Routing, StockBalance
from app.models.platform import User
from app.models.procurement import PurchaseHistory, QualityIncident, Supplier, SupplierItem
from app.models.sales import Customer, CustomerContact
from app.platform import policies
from app.platform.ids import set_floor

USERS = [
    ("USR-SE-03", "sales.exec@company.example", "Sales Executive (demo)", ["sales_exec"]),
    ("USR-SE-04", "sales.exec2@company.example", "Sales Executive 2 (demo)", ["sales_exec"]),
    ("USR-SH-01", "sales.head@company.example", "Sales Head (demo)", ["sales_head"]),
    ("USR-MD-01", "md@company.example", "Managing Director (demo)", ["management"]),
    ("USR-FN-01", "finance@company.example", "Finance (demo)", ["finance"]),
    ("USR-PE-01", "purchase.exec@company.example", "Purchase Executive (demo)", ["purchase_exec"]),
    ("USR-PM-01", "purchase.manager@company.example", "Purchase Manager (demo)", ["purchase_manager"]),
    ("USR-ST-01", "stores@company.example", "Stores (demo)", ["stores"]),
    ("USR-QA-01", "quality@company.example", "Quality (demo)", ["quality"]),
    ("USR-OP-01", "operator@company.example", "Agent Operator (demo)", ["agent_operator"]),
    ("USR-AD-01", "admin@company.example", "Platform Admin (demo)", ["platform_admin"]),
    ("USR-AU-01", "auditor@company.example", "Auditor (demo)", ["auditor"]),
]


def demo_password() -> str:
    s = get_settings()
    if s.demo_password:
        return s.demo_password
    f = s.data_dir / "demo-credentials.txt"
    if f.exists():
        return f.read_text().split("password:", 1)[1].strip().splitlines()[0]
    pw = secrets.token_urlsafe(12)
    f.write_text("Demo users (development only). Log in with any seeded e-mail and\npassword: " + pw + "\n")
    return pw


# natural key per seeded model: a row is inserted only when no row with the same key exists
_KEYS: dict[type, tuple[str, ...]] = {
    User: ("id",), Item: ("id",), StockBalance: ("item_id", "plant"), BomLine: ("parent_item_id", "component_item_id"),
    Routing: ("item_id",), PriceListEntry: ("item_id", "customer_id", "valid_from"), FxRate: ("currency", "rate_date"),
    Customer: ("id",), CustomerContact: ("email",), Supplier: ("id",), SupplierItem: ("supplier_id", "item_id"),
    PurchaseHistory: ("po_ref", "item_id"), QualityIncident: ("id",),
}


def _add_all(db: Session, objs: list) -> int:
    n = 0
    for o in objs:
        m = type(o)
        key = {k: getattr(o, k) for k in _KEYS[m]}
        if db.execute(select(m).filter_by(**key).limit(1)).first() is None:  # autoflush keeps FK order
            db.add(o)
            n += 1
    return n


def seed_system(db: Session) -> int:
    """Reference configuration (all environments). Returns the number of rows inserted."""
    from app.models.platform import Policy

    before = db.execute(select(Policy.key)).scalars().all()
    policies.seed_defaults(db)
    db.flush()
    return len(db.execute(select(Policy.key)).scalars().all()) - len(before)


def seed_demo(db: Session) -> int:
    """Demo users + Chapter 13 fixture masters (development/test/demo only). Returns rows inserted (0 = already there)."""
    if _settings().app_env == "production":
        raise RuntimeError("demo seed refused in production: demo users and fixture records are not business data")
    seed_system(db)
    pw_hash = None
    users = []
    for uid, email, name, roles in USERS:
        if db.get(User, uid) is None:
            pw_hash = pw_hash or hash_password(demo_password())
            users.append(User(id=uid, email=email, name=name, roles=roles, password_hash=pw_hash))
    n = _add_all(db, users)

    D = Decimal
    n += _add_all(db, [
        Item(id="ALU-HSG-120", description="Aluminium motor housing 120 mm, 6063-T6, anodised", item_type="FG", uom="pcs",
             spec="6063-T6, anodised", drawing_ref="KMS-HSG-120", aliases=["motor housing 120", "housing 120 mm"], hsn="7616", gst_pct=D("18")),
        Item(id="ALU-CVR-080", description="Aluminium end cover 80 mm, 6061-T6", item_type="FG", uom="pcs", spec="6061-T6",
             aliases=["end cover 80"], gst_pct=D("18")),
        Item(id="STL-BRK-045", description="Steel mounting bracket 45 mm, zinc plated", item_type="FG", uom="pcs", spec="IS 2062 E250",
             aliases=["mounting bracket 45"], gst_pct=D("18")),
        Item(id="ALU-6063-BILLET", description="Aluminium billet 6063-T6", item_type="RM", uom="kg", make_or_buy="buy",
             spec="Aluminium billet 6063-T6, mill test certificate required", gst_pct=D("18")),
    ])
    db.flush()
    n += _add_all(db, [
        StockBalance(item_id="ALU-HSG-120", plant="P1", on_hand=D("380"), reserved=D("60"), blocked=D("20"), rejected=D("0")),
        StockBalance(item_id="ALU-6063-BILLET", plant="P1", on_hand=D("250"), reserved=D("120"), blocked=D("30"), rejected=D("0")),
        StockBalance(item_id="ALU-CVR-080", plant="P1", on_hand=D("1200"), reserved=D("100"), blocked=D("0"), rejected=D("0")),
        StockBalance(item_id="STL-BRK-045", plant="P1", on_hand=D("0"), reserved=D("0"), blocked=D("0"), rejected=D("0")),
        BomLine(parent_item_id="ALU-HSG-120", component_item_id="ALU-6063-BILLET", usage_per_unit=D("0.80"), scrap_pct=D("5")),
        BomLine(parent_item_id="ALU-CVR-080", component_item_id="ALU-6063-BILLET", usage_per_unit=D("0.30"), scrap_pct=D("5")),
        Routing(item_id="ALU-HSG-120", capacity_per_day=D("50"), setup_days=1, queue_days=0, machine_cost_per_unit=D("108.00"),
                labour_cost_per_unit=D("42.00"), overhead_per_unit=D("22.50"), material_cost_basis_qty=D("0.84")),
        Routing(item_id="ALU-CVR-080", capacity_per_day=D("200"), setup_days=1, queue_days=0, machine_cost_per_unit=D("40.00"),
                labour_cost_per_unit=D("15.00"), overhead_per_unit=D("8.00"), material_cost_basis_qty=D("0.32")),
        PriceListEntry(item_id="ALU-HSG-120", unit_price=D("528.00"), valid_from=date(2026, 4, 1)),
        PriceListEntry(item_id="ALU-CVR-080", unit_price=D("215.00"), valid_from=date(2026, 4, 1)),
        FxRate(currency="USD", rate_to_inr=D("84.10"), rate_date=date(2026, 12, 1), source="Reference rate (fixture)"),
    ])
    n += _add_all(db, [
        Customer(id="CUST-0042", name="Kaveri Motion Systems Pvt Ltd", gstin="33AABCK1234F1Z5", domain="kaverimotion.example",
                 phone="+91 44 4000 1042", city="Chennai", owner_user_id="USR-SE-03", payment_terms="30 days from invoice",
                 outstanding_ar=D("125000.00"), segment="OEM"),
        Customer(id="CUST-0057", name="Deccan Pumps Ltd", gstin="36AAACD5678G1Z2", domain="deccanpumps.example", city="Hyderabad",
                 owner_user_id="USR-SE-04", credit_hold=True, outstanding_ar=D("940000.00"), segment="OEM"),
        Customer(id="CUST-0063", name="Vaigai Electricals Pvt Ltd", gstin="33AAFCV4321K1Z9", domain="vaigaielec.example", city="Madurai",
                 owner_user_id="USR-SE-03", segment="Distributor"),
    ])
    db.flush()
    n += _add_all(db, [
        CustomerContact(customer_id="CUST-0042", name="Priya Raman", email="priya.raman@kaverimotion.example", is_primary=True),
        CustomerContact(customer_id="CUST-0057", name="Ravi Kumar", email="purchase@deccanpumps.example", is_primary=True),
        CustomerContact(customer_id="CUST-0063", name="Meena S", email="meena@vaigaielec.example", is_primary=True),
    ])
    n += _add_all(db, [
        Supplier(id="SUP-011", name="Nilgiri Alloys Pvt Ltd", approved=True, email="sales@nilgirialloys.example", domain="nilgirialloys.example",
                 payment_terms_days=30, city="Coimbatore"),
        Supplier(id="SUP-019", name="Palar Metals LLP", approved=True, email="quotes@palarmetals.example", domain="palarmetals.example",
                 payment_terms_days=45, city="Vellore"),
        Supplier(id="SUP-044", name="Konkan Non-Ferrous", approved=False, email="sales@konkannf.example", domain="konkannf.example",
                 advance_pct=D("50"), city="Ratnagiri"),
    ])
    db.flush()
    n += _add_all(db, [
        SupplierItem(supplier_id="SUP-011", item_id="ALU-6063-BILLET", approved_for_item=True, lead_time_days=7, moq=D("100"), lot_size=D("50")),
        SupplierItem(supplier_id="SUP-019", item_id="ALU-6063-BILLET", approved_for_item=True, lead_time_days=12, moq=D("100"), lot_size=D("50")),
        SupplierItem(supplier_id="SUP-044", item_id="ALU-6063-BILLET", approved_for_item=False, lead_time_days=5, moq=D("100"), lot_size=D("50")),
    ])
    n += _history(db)
    n += _add_all(db, [
        QualityIncident(id="QI-2026-0031", supplier_id="SUP-011", item_id="ALU-6063-BILLET", incident_date=date(2026, 6, 12), summary="Surface pitting on 1 lot"),
        QualityIncident(id="QI-2026-0012", supplier_id="SUP-019", item_id="ALU-6063-BILLET", incident_date=date(2026, 2, 3), summary="Hardness below spec"),
        QualityIncident(id="QI-2026-0040", supplier_id="SUP-019", item_id="ALU-6063-BILLET", incident_date=date(2026, 7, 21), summary="Missing MTC"),
        QualityIncident(id="QI-2026-0058", supplier_id="SUP-019", item_id="ALU-6063-BILLET", incident_date=date(2026, 9, 30), summary="Dimensional variation"),
    ])
    for prefix, floor in [("ENQ", 417), ("QUO", 141), ("CS", 906), ("PR", 86), ("RFQ", 120), ("SQ", 300), ("CMP", 60), ("PO", 411),
                          ("SO", 518), ("APR", 300)]:
        set_floor(db, prefix, 2026, floor)
    db.flush()
    return n


def seed(db: Session) -> bool:
    """System + demo seed (start-up with SEED_DEMO_DATA=true, tests). True when anything was inserted."""
    return seed_demo(db) > 0


def _history(db: Session) -> int:
    """SUP-011: 33 deliveries due in last 12 months, 31 on time (OTD 93.94%); last PO-2026-0311 20-Nov @ 285.
    SUP-019: 100 deliveries, 81 on time (81%); last PO-2026-0254 02-Oct @ 279."""
    D = Decimal
    start = date(2025, 12, 20)
    rows = []
    for n in range(33):
        due = start + timedelta(days=n * 10)
        po_date = due - timedelta(days=7)
        late = n in (5, 17)
        rows.append(PurchaseHistory(supplier_id="SUP-011", item_id="ALU-6063-BILLET", po_ref=f"PO-H11-{n:03d}", po_date=po_date, qty=D("100"),
                                    unit_price=D("270") + D(n) / 4, due_date=due, received_date=due + timedelta(days=3 if late else 0)))
    rows.append(PurchaseHistory(supplier_id="SUP-011", item_id="ALU-6063-BILLET", po_ref="PO-2026-0311", po_date=date(2026, 11, 20),
                                qty=D("150"), unit_price=D("285.00"), due_date=None))
    for n in range(100):
        due = start + timedelta(days=n * 3)
        rows.append(PurchaseHistory(supplier_id="SUP-019", item_id="ALU-6063-BILLET", po_ref=f"PO-H19-{n:03d}", po_date=due - timedelta(days=12),
                                    qty=D("50"), unit_price=D("268") + D(n % 10) / 2, due_date=due,
                                    received_date=due + timedelta(days=2 if n % 100 < 19 else 0)))
    rows.append(PurchaseHistory(supplier_id="SUP-019", item_id="ALU-6063-BILLET", po_ref="PO-2026-0254", po_date=date(2026, 10, 2),
                                qty=D("120"), unit_price=D("279.00"), due_date=None))
    return _add_all(db, rows)
