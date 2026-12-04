"""Authentication (Argon2id, server-side sessions, CSRF double-submit), rate limiting and RBAC (Ch 19)."""
from __future__ import annotations

import hashlib
import secrets
import threading
import time
from collections import defaultdict, deque

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

_ph = PasswordHasher()  # argon2id defaults


def hash_password(pw: str) -> str:
    return _ph.hash(pw)


def verify_password(hash_: str, pw: str) -> bool:
    try:
        return _ph.verify(hash_, pw)
    except (VerifyMismatchError, InvalidHashError):
        return False


def new_token() -> tuple[str, str]:
    """Returns (raw token for cookie, sha256 stored server-side)."""
    raw = secrets.token_urlsafe(32)
    return raw, hashlib.sha256(raw.encode()).hexdigest()


def token_id(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, window_s: int = 60) -> bool:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > window_s:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()

# RBAC matrix (Ch 19.2), permission -> roles. Row-level filters are applied in the endpoints.
# platform_admin reads every business module (user decision, 04-Dec-2026, ADR-022) like auditor/agent_operator, but holds
# no write, cost, select, GRN, decide or financial-policy permission: visibility is not transaction authority.
PERMISSIONS: dict[str, set[str]] = {
    "sales.read": {"sales_exec", "sales_head", "management", "finance", "agent_operator", "auditor", "platform_admin"},
    "sales.write": {"sales_exec", "sales_head"},
    "sales.all_rows": {"sales_head", "management", "finance", "agent_operator", "auditor", "platform_admin"},
    "sales.cost_view": {"sales_head", "finance", "management"},
    "customer.ar_view": {"sales_head", "finance", "management"},
    "finance.override": {"finance"},
    "procurement.read": {"purchase_exec", "purchase_manager", "management", "finance", "stores", "quality", "agent_operator", "auditor",
                         "platform_admin"},
    "procurement.write": {"purchase_exec", "purchase_manager"},
    "procurement.select": {"purchase_exec", "purchase_manager"},
    "procurement.grn": {"stores", "purchase_manager"},
    "approvals.read": {"sales_exec", "sales_head", "management", "finance", "purchase_exec", "purchase_manager", "agent_operator", "auditor",
                       "platform_admin"},
    "approvals.decide": {"sales_exec", "sales_head", "management", "finance", "purchase_exec", "purchase_manager"},
    "agents.read": {"agent_operator", "platform_admin", "management", "sales_head", "purchase_manager", "auditor"},
    "agents.control": {"agent_operator", "platform_admin"},
    "emergency_stop": {"agent_operator", "platform_admin", "management"},
    "policies.read": {"platform_admin", "agent_operator", "sales_head", "purchase_manager", "management", "finance", "auditor"},
    "policies.write": {"platform_admin"},  # operational policies only (send window, LLM budget, procurement timers)
    # S-5 / F-03: approval authority and commercial rules (policies.FINANCIAL). Not platform_admin: a technical
    # administrator gets no financial authority (ASSUMPTION A-S5-1, P-04 §5.1 "to be signed by Finance").
    "policies.financial_write": {"finance", "management"},
    # Commercial-confidential policy values (quotation margin floor) in policy views and audit details. Was "cost viewers or
    # audit readers"; platform_admin reads the audit log (P-04 §8, IT) but gets no financial fields (ADR-022).
    "policies.margin_view": {"sales_head", "finance", "management", "auditor"},
    "audit.read": {"auditor", "platform_admin", "management", "finance"},  # P-04 §8: Management, Finance and IT
    "mail.simulate": {"platform_admin", "agent_operator", "sales_exec", "sales_head", "purchase_exec", "purchase_manager"},
}


ROLES: frozenset[str] = frozenset().union(*PERMISSIONS.values())


def has_perm(roles: list[str], perm: str) -> bool:
    return bool(set(roles) & PERMISSIONS.get(perm, set()))
