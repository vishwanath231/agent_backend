"""Standalone Master Data Management (owner authorisation 05-Dec-2026; no ERP): maintenance API, bulk import, permissions,
audit, referential integrity, standalone business-data guards, and the AG-02/AG-04 workflows on application-maintained
records only (synthetic fixtures removed from the isolated test database)."""
from __future__ import annotations

import csv
import io
from decimal import Decimal

import pytest
from openpyxl import load_workbook
from sqlalchemy import delete, select

from tests.conftest import PW, at, drain
from tests.fixtures import ENQUIRY_BODY, ENQUIRY_SUBJECT, SUP044_BODY, b64, pdf_quote_sup011, xlsx_quote_sup019

SE, SH, FN, PE, PM, ST = ("sales.exec@company.example", "sales.head@company.example", "finance@company.example",
                          "purchase.exec@company.example", "purchase.manager@company.example", "stores@company.example")
AD, AU, OP = "admin@company.example", "auditor@company.example", "operator@company.example"
GSTIN_NEW = "29AABCL1234M1Z5"


def csv_bytes(rows: list[dict]) -> bytes:
    s = io.StringIO()
    w = csv.DictWriter(s, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
    return s.getvalue().encode()


def preview(s, t, data, name="file.csv", update=False):
    return s.tc.post(f"/api/v1/master-data/{t}/import/preview", files={"file": (name, data, "text/csv")},
                     data={"update_existing": str(update).lower()}, headers={"X-CSRF-Token": s.csrf})


def commit(s, t, data, sha, name="file.csv", update=False, confirm=True):
    return s.tc.post(f"/api/v1/master-data/{t}/import/commit", files={"file": (name, data, "text/csv")},
                     data={"update_existing": str(update).lower(), "expected_sha256": sha, "confirm": str(confirm).lower()},
                     headers={"X-CSRF-Token": s.csrf})


def standalone(monkeypatch):
    from app.platform import masterdata

    monkeypatch.setattr(masterdata, "standalone", lambda: True)


# ------------------------------------------------------------------ permissions
def test_types_and_permissions_follow_existing_rbac(client, login):
    from app.core.security import has_perm

    types = {t["name"]: t for t in login(SE).get("/api/v1/master-data/types").json()["types"]}
    assert {"customers", "items", "stock", "price_list", "fx_rates", "bom_lines"} <= set(types)
    assert "customer_credit" not in types and "routings" not in types  # AR and cost data need their own permissions
    assert not any(t["can_write"] for t in types.values())
    fn = {t["name"]: t["can_write"] for t in login(FN).get("/api/v1/master-data/types").json()["types"]}
    assert fn["customer_credit"] and fn["price_list"] and fn["fx_rates"] and fn["routings"] and not fn["customers"]
    writes = ("masterdata.customer_write", "masterdata.credit_write", "masterdata.item_write", "masterdata.supplier_write",
              "masterdata.inventory_write", "masterdata.price_write", "masterdata.purchase_price_write", "masterdata.fx_write",
              "masterdata.bom_write", "masterdata.routing_write")
    for role in ("agent_operator", "auditor"):
        assert not any(has_perm([role], p) for p in writes)
    assert all(has_perm(["platform_admin"], p) for p in writes)  # ADR-025: the administrator maintains every type
    assert all(t["can_write"] for t in login(AD).get("/api/v1/master-data/types").json()["types"])
    body = {"values": {"name": "Lakshmi Precision Works", "gstin": GSTIN_NEW}}
    for who in (OP, SE, PM, FN):
        r = login(who).post("/api/v1/master-data/customers", json=body)
        assert r.status_code == 403, (who, r.status_code)
    au = login(AU)  # auditors read business data (existing RBAC) but never change it
    assert au.get("/api/v1/master-data/customers").status_code == 200 and au.post("/api/v1/master-data/customers", json=body).status_code == 403
    anon = client.get("/api/v1/master-data/types")
    assert anon.status_code == 401


# ------------------------------------------------------------------ create / edit / status / audit
def test_create_validate_duplicate_edit_deactivate_and_audit(client, login):
    sh = login(SH)
    r = sh.post("/api/v1/master-data/customers", json={"values": {"name": "Lakshmi Precision Works", "gstin": "BAD"}})
    assert r.status_code == 422 and "GSTIN" in r.text
    r = sh.post("/api/v1/master-data/customers", json={"values": {"gstin": GSTIN_NEW}})
    assert r.status_code == 422 and "name" in r.text
    r = sh.post("/api/v1/master-data/customers", json={"values": {"name": "Lakshmi Precision Works", "gstin": GSTIN_NEW,
                                                                  "domain": "lakshmiprecision.example", "city": "Coimbatore"}})
    assert r.status_code == 201, r.text
    c = r.json()["record"]
    assert c["id"].startswith("CUST-2026-") and c["_data_mode"] == "live" and c["_source_system"] == "standalone" and c["active"]
    # duplicates: same GSTIN, same normalised name, public mail domain
    r = sh.post("/api/v1/master-data/customers", json={"values": {"name": "Other Co", "gstin": GSTIN_NEW}})
    assert r.status_code == 422 and "duplicate: GSTIN" in r.text
    r = sh.post("/api/v1/master-data/customers", json={"values": {"name": "LAKSHMI PRECISION WORKS PVT LTD"}})
    assert r.status_code == 422 and "duplicate" in r.text
    r = sh.post("/api/v1/master-data/customers", json={"values": {"name": "Gmail Buyer", "domain": "gmail.com"}})
    assert r.status_code == 422 and "public mail domain" in r.text
    # edit needs If-Match; stale version refused; change audited with before/after
    url = f"/api/v1/master-data/customers/{c['id']}"
    assert sh.patch(url, json={"values": {"city": "Tiruppur"}}).status_code == 428
    assert sh.patch(url, json={"values": {"city": "Tiruppur"}}, headers={"If-Match": "99"}).status_code == 412
    r = sh.patch(url, json={"values": {"city": "Tiruppur", "id": "HACK-1"}}, headers={"If-Match": str(c["_row_version"])})
    assert r.status_code == 200 and r.json()["changed"] == ["city"] and r.json()["record"]["id"] == c["id"]  # key never changes
    # deactivate needs a reason; there is no delete
    v = r.json()["record"]["_row_version"]
    assert sh.post(f"{url}/status", json={"active": False, "reason": ""}, headers={"If-Match": str(v)}).status_code == 422
    r = sh.post(f"{url}/status", json={"active": False, "reason": "merged into another account"}, headers={"If-Match": str(v)})
    assert r.status_code == 200 and r.json()["record"]["active"] is False
    assert sh.delete(url).status_code in {404, 405}
    d = sh.get(url).json()
    acts = [h["action"] for h in d["history"]]
    assert acts == ["masterdata.deactivated", "masterdata.updated", "masterdata.created"]
    assert d["history"][1]["details"]["changes"] == {"city": ["Coimbatore", "Tiruppur"]}
    assert set(d["references"]) == {"enquiries", "quotations", "contacts", "price_list"}
    # the customer's own activity timeline (existing endpoint) shows the master-data history too
    found = sh.get("/api/v1/master-data/customers?q=lakshmi").json()["items"]
    assert [x["id"] for x in found] == [c["id"]]
    assert c["id"] in {x["id"] for x in sh.get("/api/v1/master-data/customers?active=false").json()["items"]}
    assert c["id"] not in {x["id"] for x in sh.get("/api/v1/master-data/customers?active=true").json()["items"]}
    assert all(x["item_type"] == "RM" for x in sh.get("/api/v1/master-data/items?f_item_type=RM").json()["items"])
    tl = login(SE).get(f"/api/v1/audit/{c['id']}/history").json()["items"]
    assert {"masterdata.created", "masterdata.updated", "masterdata.deactivated"} <= {x["action"] for x in tl}


def test_referential_integrity_and_business_rules(client, login):
    pm, fn, st = login(PM), login(FN), login(ST)
    cases = [
        (fn, "price_list", {"item_id": "NOPE-1", "unit_price": "10", "valid_from": "2026-12-01"}, "does not exist"),
        (fn, "price_list", {"item_id": "ALU-HSG-120", "unit_price": "10", "valid_from": "2026-12-01", "currency": "USD"}, "only INR"),
        (fn, "price_list", {"item_id": "ALU-HSG-120", "unit_price": "10", "valid_from": "2026-12-01"}, "overlaps"),  # fixture entry open-ended
        (pm, "bom_lines", {"parent_item_id": "ALU-HSG-120", "component_item_id": "ALU-HSG-120", "usage_per_unit": "1"}, "own component"),
        (pm, "bom_lines", {"parent_item_id": "ALU-6063-BILLET", "component_item_id": "ALU-HSG-120", "usage_per_unit": "1"}, "finished good"),
        (fn, "routings", {"item_id": "ALU-6063-BILLET", "capacity_per_day": "1", "machine_cost_per_unit": "1", "labour_cost_per_unit": "1",
                          "overhead_per_unit": "1"}, "bought item"),
        (st, "stock", {"item_id": "ALU-CVR-080", "plant": "P2", "on_hand": "5", "reserved": "6"}, "exceed on hand"),
        (fn, "fx_rates", {"currency": "EUR", "rate_to_inr": "90", "rate_date": "2027-01-01", "source": "RBI"}, "future"),
        (pm, "purchase_prices", {"supplier_id": "SUP-011", "item_id": "ALU-6063-BILLET", "po_ref": "PO-X", "po_date": "2026-12-01", "qty": "0",
                                 "unit_price": "1"}, "greater than 0"),
    ]
    for s, t, vals, msg in cases:
        r = s.post(f"/api/v1/master-data/{t}", json={"values": vals})
        assert r.status_code == 422 and msg in r.text, (t, vals, r.text)
    # an inactive referenced record is refused
    pm.post("/api/v1/master-data/items", json={"values": {"id": "TMP-RM-1", "description": "Temporary rod", "item_type": "RM", "uom": "KG",
                                                          "make_or_buy": "buy"}})
    it = pm.get("/api/v1/master-data/items/TMP-RM-1").json()["record"]
    pm.post("/api/v1/master-data/items/TMP-RM-1/status", json={"active": False, "reason": "not used any more"},
            headers={"If-Match": str(it["_row_version"])})
    r = st.post("/api/v1/master-data/stock", json={"values": {"item_id": "TMP-RM-1", "plant": "P1", "on_hand": "1"}})
    assert r.status_code == 422 and "inactive" in r.text


# ------------------------------------------------------------------ bulk import
def test_bulk_import_preview_confirm_all_or_nothing_and_updates(client, login, monkeypatch):
    from app.db import SessionLocal
    from app.models.platform import Artifact, AuditLog
    from app.models.sales import Customer

    sh = login(SH)
    bad = csv_bytes([
        {"id": "", "name": "Arun Gears", "gstin": "33AAACA1111A1Z1", "city": "Chennai", "owner_user_id": ""},
        {"id": "", "name": "", "gstin": "33AAACA2222A1Z2", "city": "Madurai", "owner_user_id": ""},              # name missing
        {"id": "", "name": "Bharat Castings", "gstin": "NOTGST", "city": "Salem", "owner_user_id": ""},           # bad GSTIN
        {"id": "", "name": "Chola Forge", "gstin": "33AAACA1111A1Z1", "city": "Trichy", "owner_user_id": ""},     # same GSTIN as row 2
        {"id": "", "name": "Deccan Tools", "gstin": "", "city": "Hosur", "owner_user_id": "USR-NOBODY"},          # unknown user
    ])
    p = preview(sh, "customers", bad).json()
    assert p["can_commit"] is False and p["summary"]["error"] == 3 and p["summary"]["create"] == 2
    errs = {r["row"]: r["errors"] for r in p["rows"] if r["errors"]}
    assert set(errs) == {3, 4, 6} and "name" in errs[3][0] and "GSTIN" in errs[4][0] and "does not exist" in errs[6][0]
    # row 5 duplicates row 2's GSTIN: caught when committing the first one would collide -> the whole import is refused anyway
    r = commit(sh, "customers", bad, p["sha256"])
    assert r.status_code == 409 and r.json()["code"] == "IMPORT_INVALID"
    with SessionLocal() as db:
        assert db.execute(select(Customer).where(Customer.name == "Arun Gears")).first() is None  # nothing written
    good = csv_bytes([
        {"id": "", "name": "Arun Gears", "gstin": "33AAACA1111A1Z1", "city": "Chennai", "owner_user_id": "USR-SH-01"},
        {"id": "", "name": "Deccan Tools", "gstin": "", "city": "Hosur", "owner_user_id": ""},
    ])
    p = preview(sh, "customers", good).json()
    assert p["can_commit"] and p["summary"] == {"create": 2, "update": 0, "unchanged": 0, "error": 0}
    assert commit(sh, "customers", good, p["sha256"], confirm=False).status_code == 422          # explicit confirmation
    assert commit(sh, "customers", good, "0" * 64).status_code == 409                             # file changed since preview
    assert commit(login(SE), "customers", good, p["sha256"]).status_code == 403                   # not a maintainer
    # transaction safety: a failure on the 2nd record leaves nothing behind
    from app.platform import mdm

    real, calls = mdm.write, []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("disk full")
        return real(*a, **k)

    monkeypatch.setattr(mdm, "write", flaky)
    with pytest.raises(RuntimeError):
        commit(sh, "customers", good, p["sha256"])
    monkeypatch.setattr(mdm, "write", real)
    with SessionLocal() as db:
        assert db.execute(select(Customer).where(Customer.name == "Arun Gears")).first() is None
    r = commit(sh, "customers", good, p["sha256"], name="customers-dec.csv")
    assert r.status_code == 200 and r.json()["created"] == 2, r.text
    art_id = r.json()["artifact_id"]
    with SessionLocal() as db:
        arun = db.execute(select(Customer).where(Customer.name == "Arun Gears")).scalar_one()
        assert arun.data_mode == "live" and arun.source_system == "standalone"
        imp = db.execute(select(AuditLog).where(AuditLog.action == "masterdata.import")).scalar_one()
        assert imp.actor == "USR-SH-01" and imp.details["filename"] == "customers-dec.csv" and imp.details["sha256"] == p["sha256"]
        assert imp.details["created"] == 2 and db.get(Artifact, art_id).kind == "master_data_import"
        per_row = db.execute(select(AuditLog).where(AuditLog.action == "masterdata.created", AuditLog.entity_id == arun.id)).scalar_one()
        assert per_row.details["source"].startswith(f"import:{art_id} row")
    # the source file: maintainers only
    assert sh.get(f"/api/v1/artifacts/{art_id}").status_code == 200
    assert login(SE).get(f"/api/v1/artifacts/{art_id}").status_code == 404
    # re-import never overwrites silently; with explicit update: blank cells keep values, unchanged rows skipped
    upd = csv_bytes([{"id": arun.id, "name": "Arun Gears", "gstin": "", "city": "Coimbatore", "owner_user_id": ""}])
    p = preview(sh, "customers", upd).json()
    assert not p["can_commit"] and "confirm 'update existing records'" in p["rows"][0]["errors"][0]
    p = preview(sh, "customers", upd, update=True).json()
    assert p["can_commit"] and p["rows"][0]["action"] == "update" and p["rows"][0]["changes"] == {"city": ["Chennai", "Coimbatore"]}
    assert commit(sh, "customers", upd, p["sha256"], update=True).json()["updated"] == 1
    with SessionLocal() as db:
        c = db.get(Customer, arun.id)
        assert c.city == "Coimbatore" and c.gstin == "33AAACA1111A1Z1" and c.owner_user_id == "USR-SH-01"


def test_import_column_mapping(client, login):
    st = login(ST)
    data = csv_bytes([{"Material": "ALU-CVR-080", "Store": "P9", "Qty on hand": "40"}])
    r = st.tc.post("/api/v1/master-data/stock/import/preview", files={"file": ("s.csv", data, "text/csv")},
                   data={"mapping": '{"Material": "item_id", "Store": "plant", "Qty on hand": "on_hand"}'}, headers={"X-CSRF-Token": st.csrf})
    assert r.status_code == 200 and r.json()["can_commit"] and r.json()["rows"][0]["action"] == "create"
    r = st.tc.post("/api/v1/master-data/stock/import/preview", files={"file": ("s.csv", data, "text/csv")}, headers={"X-CSRF-Token": st.csrf})
    assert not r.json()["can_commit"] and any("unknown column 'Material'" in e for e in r.json()["header_errors"])


def test_templates_export_and_formula_injection(client, login):
    sh, fn = login(SH), login(FN)
    r = sh.get("/api/v1/master-data/customers/template?format=xlsx")
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Template", "Fields"]
    assert [c.value for c in wb["Template"][1]] == ["id", "name", "gstin", "domain", "phone", "city", "segment", "payment_terms",
                                                    "owner_user_id", "active"]
    assert sh.get("/api/v1/master-data/customers/template?format=csv").content.decode("utf-8-sig").strip().startswith("id,name,gstin")
    cr = fn.get("/api/v1/master-data/customer_credit/template?format=csv").content.decode("utf-8-sig").strip()
    assert cr == "id,credit_hold,outstanding_ar,payment_terms"
    sh.post("/api/v1/master-data/customers", json={"values": {"name": "=HYPERLINK(\"http://x\")", "city": "+91 test"}})
    out = sh.get("/api/v1/master-data/customers/export?format=csv").content.decode("utf-8-sig")
    assert "'=HYPERLINK" in out and "'+91 test" in out
    x = sh.get("/api/v1/master-data/items/export?format=xlsx")
    assert load_workbook(io.BytesIO(x.content)).active["A1"].value == "id"


def test_sensitive_master_data_is_masked_in_the_audit_log(client, login):
    pm, fn = login(PM), login(FN)
    assert pm.post("/api/v1/master-data/items", json={"values": {"id": "NEW-FG-1", "description": "New flange 90 mm", "item_type": "FG",
                                                                 "uom": "PCS"}}).status_code == 201
    r = fn.post("/api/v1/master-data/routings", json={"values": {"item_id": "NEW-FG-1", "capacity_per_day": "100", "machine_cost_per_unit": "9.5",
                                                                 "labour_cost_per_unit": "4", "overhead_per_unit": "2"}})
    assert r.status_code == 201, r.text
    entry = lambda s: next(x for x in s.get("/api/v1/audit?limit=50").json()["items"] if x.get("entity_type") == "md:routings")  # noqa: E731
    masked = entry(login(AU))  # the auditor reads the audit log but not the costs (no sales.cost_view)
    assert masked.get("masked") and all(v == ["***", "***"] for v in masked["details"]["changes"].values())
    assert not entry(login(AD)).get("masked")  # ADR-025: the administrator sees everything
    full = entry(fn)
    assert full["details"]["changes"]["machine_cost_per_unit"] == [None, "9.5"]


# ------------------------------------------------------------------ standalone guards
def test_standalone_mode_never_invents_stock_dates_prices_fx_or_credit(client, login, monkeypatch):
    from datetime import date, timedelta

    from app.core.timeutil import now
    from app.db import SessionLocal
    from app.models.master import FxRate, StockBalance
    from app.models.sales import Customer, Quotation
    from app.agents.stubs import peers
    from app.agents.procurement import service as psvc
    from app.agents.sales import service as ssvc

    standalone(monkeypatch)
    with SessionLocal() as db:
        # fixture (simulated) stock is ignored: no availability instead of a computed zero
        a = peers.availability(db, "ALU-HSG-120", Decimal("10"), "P1", None)
        assert "unavailable" in a and "no active stock record" in a["unavailable"]
        sb = db.execute(select(StockBalance).where(StockBalance.item_id == "ALU-HSG-120")).scalar_one()
        sb.data_mode, sb.as_of = "live", now() - timedelta(days=30)
        db.flush()
        assert "older than 7 days" in peers.availability(db, "ALU-HSG-120", Decimal("10"), "P1", None)["unavailable"]
        sb.as_of = now()
        db.flush()
        assert peers.availability(db, "ALU-HSG-120", Decimal("10"), "P1", None)["available"] == "300"
        # FX: a rate older than the limit is not used (gap for a person)
        db.add(FxRate(currency="EUR", rate_to_inr=Decimal("91"), rate_date=date(2026, 11, 1), source="RBI", data_mode="live"))
        db.flush()
        assert psvc.fx_rate(db, "EUR", date(2026, 12, 7)) is None
        assert psvc.fx_rate(db, "USD", date(2026, 12, 7)) is None  # fixture rate ignored
        # credit: not verified by Finance -> send approval blocked
        q = Quotation(id="QUO-T-1", version=1, customer_id="CUST-0042", status="draft", currency="INR")
        cust = db.get(Customer, "CUST-0042")
        cust.data_mode = "live"
        db.flush()
        assert ssvc.policy_checks(db, q)["blocked"] == "CREDIT_UNVERIFIED"
        cust.credit_verified_at = now()
        db.flush()
        assert ssvc.policy_checks(db, q)["blocked"] is None
        cust.active = False
        db.flush()
        assert ssvc.policy_checks(db, q)["blocked"] == "CUSTOMER_INACTIVE"
        from app.platform import ops

        codes = {a["code"] for a in ops.evaluate(ops.snapshot(db))}
        assert "SYNTHETIC_MASTER_DATA" in codes  # the fixtures still present in this test database
        db.rollback()
    # production date and price from the agents (through the task runtime)
    from app.platform.runtime import CAPABILITIES, Ctx
    from app.models.platform import Task

    with SessionLocal() as db:
        t = Task(id="TSK-MD-1", agent_id="AG-05", capability="PRD.LEADTIME_ESTIMATE", input={}, workflow_id=None)
        ctx = lambda cap, i: Ctx(db=db, task=t, agent_id="AG-05", capability=cap, input=i, trace_id="t")  # noqa: E731
        env = CAPABILITIES["PRD.LEADTIME_ESTIMATE"].handler(ctx("PRD.LEADTIME_ESTIMATE", {"item_id": "ALU-HSG-120", "qty_to_make": "200"}))
        assert env.status == "completed_with_gaps" and "earliest_finish" not in (env.data or {})
        env = CAPABILITIES["FIN.PRICE_QUOTE"].handler(ctx("FIN.PRICE_QUOTE", {"item_id": "ALU-HSG-120", "qty": "100"}))
        assert env.status == "completed_with_gaps" and not (env.data or {}).get("suggested_price")  # fixture cost basis ignored
        db.rollback()


def test_live_profiles_refuse_synthetic_master_data_and_demo_seed(fresh_db, monkeypatch):
    import app.main as main
    from app.core.config import Settings
    from app.db import SessionLocal
    from app.platform import ops
    from app import seed

    live = Settings(_env_file=None, app_env="pilot", secret_key="9f1c2e7a4b6d8e0f3a5c7e9b1d3f5a7c9e1b3d5f7a9c1e3b5d7f9a1c3e5b7d9f",
                    database_url="postgresql+psycopg://agents_app:x@127.0.0.1/x", cookie_secure=True, cors_origins="", llm_mode="gateway",
                    litellm_sales_api_key="k", litellm_procurement_api_key="k", allow_simulated_integrations=True, demo_password="")
    monkeypatch.setattr(main, "get_settings", lambda: live)
    monkeypatch.setattr(ops, "db_role_problems", lambda c: [])
    with pytest.raises(RuntimeError, match="synthetic \\(fixture\\) master data present"):
        main.check_environment()
    monkeypatch.setattr(seed, "_settings", lambda: live)
    with SessionLocal() as db, pytest.raises(RuntimeError, match="demo seed refused in pilot"):
        seed.seed_demo(db)


# ------------------------------------------------------------------ AG-02 / AG-04 on application-maintained data only
ORDER = [("items", PM, False), ("customers", SH, False), ("customer_contacts", SH, False), ("customer_credit", FN, True),
         ("suppliers", PM, False), ("supplier_items", PM, False), ("purchase_prices", PM, False), ("stock", ST, False),
         ("price_list", FN, False), ("fx_rates", FN, False), ("bom_lines", PM, False), ("routings", FN, False)]


def _purge_fixture_master_data():
    """Remove every synthetic master row from the isolated _test database, as a clean production database has none."""
    from app.db import SessionLocal
    from app.models.master import BomLine, FxRate, Item, PriceListEntry, Routing, StockBalance
    from app.models.procurement import PurchaseHistory, QualityIncident, Supplier, SupplierItem, SupplierPerformance
    from app.models.sales import Customer, CustomerContact

    with SessionLocal() as db:
        for m in (SupplierPerformance, QualityIncident, PurchaseHistory, SupplierItem, PriceListEntry, StockBalance, BomLine, Routing,
                  FxRate, CustomerContact, Customer, Supplier, Item):
            db.execute(delete(m))
        db.commit()


def test_workflows_run_on_application_maintained_master_data_only(client, login, monkeypatch):
    """Export the synthetic test master data through the module, delete every fixture row, re-import it through the
    validated, audited import as the authorised roles, then run enquiry -> quotation, shortage -> PR -> RFQ, supplier
    quotations -> comparison (SQ-0) and selection -> PO preparation in standalone mode."""
    from app.db import SessionLocal
    from app.platform import masterdata

    sessions = {e: login(e) for e in {SE, SH, FN, PE, PM, ST}}
    exports = {t: sessions[FN].get(f"/api/v1/master-data/{t}/export?format=csv").content for t, _, _ in ORDER}
    _purge_fixture_master_data()
    standalone(monkeypatch)
    for t, who, update in ORDER:
        p = preview(sessions[who], t, exports[t], name=f"{t}.csv", update=update)
        assert p.status_code == 200 and p.json()["can_commit"], (t, p.json()["header_errors"], [r for r in p.json()["rows"] if r["errors"]][:3])
        r = commit(sessions[who], t, exports[t], p.json()["sha256"], name=f"{t}.csv", update=update)
        assert r.status_code == 200, (t, r.text)
    with SessionLocal() as db:
        assert masterdata.simulated_counts(db) == {}  # no synthetic master data left

    se, sh, pe, pm = sessions[SE], sessions[SH], sessions[PE], sessions[PM]

    def send_mail(s, mailbox, frm, subject, body, attachments=None):
        r = s.post("/api/v1/mail/inbound", json={"mailbox": mailbox, "from_addr": frm, "subject": subject, "body": body,
                                                 "attachments": attachments or []})
        assert r.status_code == 201, r.text
        drain()

    def decide(s, apr_id):
        a = s.get(f"/api/v1/approvals/{apr_id}").json()
        r = s.post(f"/api/v1/approvals/{apr_id}/decision", json={"decision": "approve", "artifact_hash": a["artifact_hash"]})
        assert r.status_code == 200, r.text
        drain()

    # --- customer enquiry -> quotation
    send_mail(se, "sales", "priya.raman@kaverimotion.example", ENQUIRY_SUBJECT, ENQUIRY_BODY)
    enq = se.get(f"/api/v1/sales/enquiries/{se.get('/api/v1/sales/enquiries').json()['items'][0]['id']}").json()
    assert enq["customer_id"] == "CUST-0042"
    line = enq["lines"][0]
    assert line["item_id"] == "ALU-HSG-120" and Decimal(line["qty"]) == 500
    av = line["availability"]
    assert av["data_mode"] == "live" and (Decimal(av["data"]["available"]), Decimal(av["data"]["shortage_qty"])) == (300, 200)
    assert "earliest_finish" not in line["leadtime"]["data"] and "production_date" in line["leadtime"]["missing_fields"]
    pr_data = line["pricing"]["data"]
    assert (pr_data["cost_total"], pr_data["suggested_price"]) == ("411.90", "528.0000") and line["pricing"]["data_mode"] == "live"
    mats = line["supply"]["materials"]
    assert mats[0]["item_id"] == "ALU-6063-BILLET" and Decimal(mats[0]["shortage_qty"]) == 68
    q = sh.get(f"/api/v1/sales/quotations/{enq['quotation']['id']}").json()
    assert q["grand_total"] == "311520.00" and q["lines"][0]["promised_date"] is None  # no invented delivery commitment
    assert any("delivery date to be confirmed" in g for g in q["gaps"])
    assert q["status"] == "pending_approval"  # credit verified by Finance through the credit import
    decide(sh, q["approval_id"])
    assert sh.get(f"/api/v1/sales/quotations/{q['id']}").json()["status"] == "sent"

    # --- material shortage -> requisition sized from maintained MOQ/lot -> RFQ to approved maintained suppliers
    sht = pm.get("/api/v1/procurement/shortages").json()["items"]
    assert len(sht) == 1 and Decimal(sht[0]["shortage_qty"]) == 68
    pr = pm.get(f"/api/v1/procurement/requisitions/{sht[0]['pr_id']}").json()
    assert Decimal(pr["lines"][0]["qty"]) == 100
    rfq = pe.get("/api/v1/procurement/rfqs").json()["items"][0]
    assert {s["supplier_id"] for s in rfq["suppliers"]} == {"SUP-011", "SUP-019"}
    r = pe.post(f"/api/v1/procurement/rfqs/{rfq['id']}/suppliers",
                json={"supplier_id": "SUP-044", "exception_reason": "price discovery; supplier under qualification"})
    assert r.status_code == 200
    r = pe.post(f"/api/v1/procurement/rfqs/{rfq['id']}/submit-send")
    decide(pm, r.json()["approval_id"])

    # --- supplier quotations (e-mail, PDF, Excel) -> comparison with the SQ-0 guard
    at(2026, 12, 8, 15, 20)
    send_mail(pe, "purchase", "sales@nilgirialloys.example", f"Re: RFQ {rfq['id']} quotation", "Please find our quotation attached.",
              [{"filename": "SQ-Nilgiri.pdf", "content_type": "application/pdf", "content_b64": b64(pdf_quote_sup011())}])
    send_mail(pe, "purchase", "sales@konkannf.example", f"Re: RFQ {rfq['id']}", SUP044_BODY.format(rfq=rfq["id"]))
    at(2026, 12, 9, 11, 45)
    send_mail(pe, "purchase", "quotes@palarmetals.example", f"Re: RFQ {rfq['id']} - our offer", "Quotation attached.",
              [{"filename": "Palar-quote.xlsx", "content_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "content_b64": b64(xlsx_quote_sup019())}])
    sqs = {s["supplier_id"]: s for s in pe.get("/api/v1/procurement/supplier-quotations").json()["items"]}
    assert set(sqs) == {"SUP-011", "SUP-019", "SUP-044"}
    assert sqs["SUP-011"]["landed_unit_cost"] == "294.00" and sqs["SUP-011"]["status"] == "accepted_for_comparison"
    at(2026, 12, 10, 10, 0)
    cmp_id = pe.get(f"/api/v1/procurement/rfqs/{rfq['id']}").json()["comparison_id"]
    c = pm.post(f"/api/v1/procurement/comparisons/{cmp_id}/recompute").json()
    rows = {r["supplier_id"]: r for r in c["rows"]}
    assert c["recommended_supplier_id"] == "SUP-011" and not rows["SUP-044"]["eligible"]

    # --- purchase-order preparation after the customer order confirms the demand
    opp = se.get("/api/v1/sales/opportunities").json()["items"][0]
    r = se.post(f"/api/v1/sales/opportunities/{opp['id']}/stage", json={"stage": "won", "customer_po_ref": "KMS/PO/7781"},
                headers={"If-Match": str(opp["row_version"])})
    assert r.status_code == 200, r.text
    drain()
    r = pe.post(f"/api/v1/procurement/comparisons/{cmp_id}/selection",
                json={"supplier_quotation_id": rows["SUP-011"]["supplier_quotation_id"], "reason": "highest score, approved supplier"})
    assert r.status_code == 200, r.text
    drain()
    decide(pm, r.json()["approval_id"])
    po = pm.get("/api/v1/procurement/purchase-orders").json()["items"][0]
    assert po["status"] == "pending_approval" and po["lines"][0]["unit_price"] == "279.00" and po["grand_total"] == "34692.00"
    assert login("auditor@company.example").get("/api/v1/audit/verify").json()["intact"] is True
    assert PW  # demo users only stand in for the provisioned named users of a real deployment
