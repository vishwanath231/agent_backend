"""P-04 §8 "Audit log readable by Management, Finance, and IT" (review finding F-04 / M-09). Read-only for everyone:
the log is append-only (trigger + grants) and the API has no write path to it."""
from __future__ import annotations

import pytest

READERS = ["finance@company.example", "md@company.example", "auditor@company.example", "admin@company.example"]
NOT_READERS = ["sales.exec@company.example", "sales.head@company.example", "purchase.exec@company.example",
               "purchase.manager@company.example", "stores@company.example", "quality@company.example",
               "operator@company.example"]


@pytest.mark.parametrize("email", READERS)
def test_audit_log_readers(login, email):
    s = login(email)
    assert "audit.read" in s.user["permissions"]
    r = s.get("/api/v1/audit")
    assert r.status_code == 200, r.text
    assert isinstance(r.json()["items"], list)
    v = s.get("/api/v1/audit/verify")
    assert v.status_code == 200 and v.json()["intact"] is True


@pytest.mark.parametrize("email", NOT_READERS)
def test_audit_log_refused_for_other_roles(login, email):
    s = login(email)
    assert "audit.read" not in s.user["permissions"]
    assert s.get("/api/v1/audit").status_code == 403
    assert s.get("/api/v1/audit/verify").status_code == 403


def test_finance_audit_access_is_read_only(login):
    fin = login("finance@company.example")
    for method, url in (("post", "/api/v1/audit"), ("put", "/api/v1/audit"), ("delete", "/api/v1/audit")):
        r = getattr(fin, method)(url) if method == "delete" else getattr(fin, method)(url, json={})
        assert r.status_code in {404, 405}, (method, r.status_code)
    # Reading the audit log grants no write path. Finance's policy right (S-5) covers approval/financial policies only,
    # with If-Match, reason and sign-off; operational policies stay with the platform administrator.
    assert fin.put("/api/v1/policies/send_window", json={"value": {"enforce": True, "days": "Mon-Sat", "start": 9, "end": 19},
                                                          "reason": "x"}, headers={"If-Match": "1"}).status_code == 403
    assert fin.put("/api/v1/policies/approval_bands", json={"value": {"B1_max": "1", "B2_max": "2"}}).status_code == 428
