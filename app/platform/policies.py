"""Policy store with documented defaults (AS-03 bands, AS-04 validity, AS-06 weights, OQ defaults).

Values are configuration, editable by platform_admin via API-72. Defaults are DEMO values
(see docs/implementation/open-questions.md) and must be signed off before production (CK-BA-01).
"""
from __future__ import annotations

import copy
from typing import Any

from sqlalchemy.orm import Session

from app.models.platform import Policy
from app.platform import audit

DEFAULTS: dict[str, dict[str, Any]] = {
    "approval_bands": {
        "value": {"B1_max": "25000", "B2_max": "1000000"},
        "description": "AS-03 demo bands in INR (grand total incl. GST)",
    },
    "approval_matrix": {
        "value": {
            "AP-QUO-SEND": {"B1": [["sales_exec", "sales_head"]], "B2": [["sales_head"]], "B3": [["management"]]},
            "AP-DISC": {"B1": [["sales_head"]], "B2": [["sales_head"]], "B3": [["management"]]},
            "AP-DEL-COMMIT": {"B1": [["sales_head"]], "B2": [["sales_head"]], "B3": [["management"]]},
            "AP-RFQ-SEND": {"B1": [["purchase_exec", "purchase_manager"]], "B2": [["purchase_manager"]], "B3": [["purchase_manager"]]},
            "AP-SUP-SELECT": {"B1": [["purchase_manager"]], "B2": [["purchase_manager"]], "B3": [["purchase_manager"], ["finance"]]},
            "AP-PO-ISSUE": {"B1": [["purchase_exec", "purchase_manager"]], "B2": [["purchase_manager"]], "B3": [["purchase_manager"], ["finance"]]},
        },
        "description": "P-04 §5.1 roles per band; inner list = any of these roles; outer list = sequential stages",
    },
    "approval_expiry_days": {"value": {"days": 7}, "description": "Approval expiry (shorter of this and quote validity)"},
    "quotation": {
        "value": {"validity_days": 15, "min_margin_pct": "18", "gst_pct": "18",
                  "payment_terms": "30 days from invoice", "delivery_terms": "DAP customer site",
                  "followup_offsets_bd": [3, 7], "followups_need_approval": True},
        "description": "SA-BR-03 validity (AS-04), margin policy floor, OQ-16 follow-up approval",
    },
    "procurement": {
        "value": {"rfq_send_requires_approval": True, "rfq_response_days": 3, "price_stale_days": 60,
                  "footing_tolerance_inr": "1", "otd_alert_pct": "85", "auto_include_unapproved": False,
                  "po_requires_confirmed_demand": True},
        "description": "OQ-10 RFQ approval always; OQ-12 PO only after order.confirmed; PR-BR-09 tolerance",
    },
    "scoring_weights": {
        "value": {"price": 30, "delivery": 20, "quality": 20, "spec": 15, "reliability": 10, "payment": 5},
        "description": "AS-06 weighted model; must sum to 100 and price < 100 (PR-BR-02)",
    },
    "send_window": {"value": {"enforce": False, "days": "Mon-Sat", "start": 9, "end": 19},
                    "description": "OQ-17 customer/supplier send window (IST); enforcement off in demo"},
    "llm_budget": {"value": {"daily_inr": "2000"}, "description": "Daily LLM spend cap"},
    "fault_injection": {"value": {"mail_send_fail": 0, "peer_unavailable": []},
                        "description": "DEV ONLY: simulate adapter failures; ignored in production"},
}


def get(db: Session, key: str) -> dict[str, Any]:
    row = db.get(Policy, key)
    if row is not None:
        return copy.deepcopy(row.value)
    return copy.deepcopy(DEFAULTS[key]["value"])


def put(db: Session, key: str, value: dict[str, Any], actor: str) -> Policy:
    if key == "scoring_weights":
        validate_weights(value)
    row = db.get(Policy, key)
    old = row.value if row else None
    if row is None:
        row = Policy(key=key, value=value, description=DEFAULTS.get(key, {}).get("description"), created_by=actor)
        db.add(row)
    else:
        row.value = value
        row.row_version += 1
        row.updated_by = actor
    audit.record(db, actor, "policy.update", "policy", key, {"old": old, "new": value})
    db.flush()
    return row


def validate_weights(w: dict[str, Any]) -> None:
    from app.core.errors import Invalid

    keys = {"price", "delivery", "quality", "spec", "reliability", "payment"}
    if set(w) != keys:
        raise Invalid(f"weights must have exactly {sorted(keys)}", code="WEIGHTS_INVALID")
    if any(int(v) < 0 for v in w.values()) or sum(int(v) for v in w.values()) != 100:
        raise Invalid("weights must be non-negative and sum to 100", code="WEIGHTS_INVALID")
    if int(w["price"]) >= 100:
        raise Invalid("price weight must be < 100 (PR-BR-02: not price only)", code="WEIGHTS_INVALID")


def seed_defaults(db: Session) -> None:
    for k, d in DEFAULTS.items():
        if db.get(Policy, k) is None:
            db.add(Policy(key=k, value=d["value"], description=d["description"]))
