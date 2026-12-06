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


_DUMMY_HASH: list[str] = []


def burn_password_check(pw: str) -> None:
    """Spend the same Argon2 time as a real check when the account does not exist, so response time does not reveal
    which e-mail addresses have accounts."""
    if not _DUMMY_HASH:
        _DUMMY_HASH.append(_ph.hash(secrets.token_urlsafe(16)))
    verify_password(_DUMMY_HASH[0], pw)


# Password rules for accounts created or reset by an administrator (scripts/manage_users.py). Length over composition
# (NIST SP 800-63B §5.1.1): at least 12 characters, not a well-known password, not derived from the account's e-mail.
PASSWORD_MIN_LENGTH = 12
PASSWORD_MAX_LENGTH = 128
_COMMON = {"password", "password1", "password123", "passw0rd", "123456789012", "qwertyuiop12", "letmein12345", "welcome12345",
           "changeme1234", "administrator", "admin1234567", "iloveyou1234", "manufacturing", "procurement1", "sales1234567"}


def password_problems(pw: str, email: str = "") -> list[str]:
    out = []
    if len(pw) < PASSWORD_MIN_LENGTH:
        out.append(f"at least {PASSWORD_MIN_LENGTH} characters")
    if len(pw) > PASSWORD_MAX_LENGTH:
        out.append(f"at most {PASSWORD_MAX_LENGTH} characters")
    low = pw.lower()
    if low in _COMMON or len(set(pw)) < 5:
        out.append("not a common or repetitive password")
    local = email.split("@", 1)[0].lower()
    if len(local) >= 4 and local in low:
        out.append("must not contain the e-mail name")
    return out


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
# platform_admin holds EVERY permission in every module (user decision 06-Dec-2026, ADR-025, supersedes the read-only
# admin of ADR-022): it is added to each row below by code, so a permission added later includes it automatically.
# The rows list the business roles only.
ADMIN_ROLE = "platform_admin"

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
    # S-5 / F-03: approval authority and commercial rules (policies.FINANCIAL), P-04 §5.1 "to be signed by Finance".
    "policies.financial_write": {"finance", "management"},
    # Commercial-confidential policy values (quotation margin floor) in policy views and audit details.
    "policies.margin_view": {"sales_head", "finance", "management", "auditor"},
    "audit.read": {"auditor", "platform_admin", "management", "finance"},  # P-04 §8: Management, Finance and IT
    "mail.simulate": {"platform_admin", "agent_operator", "sales_exec", "sales_head", "purchase_exec", "purchase_manager"},
    # Standalone master data maintenance (owner authorisation 05-Dec-2026, no ERP). Business owners (and the administrator,
    # ADR-025); operators and auditors read but never change master data. Role mapping = ASSUMPTION A-MD-1 (owner to
    # confirm): customers/contacts Sales Head; credit, sales prices, FX and routing costs Finance; items Purchase Manager
    # and Sales Head; suppliers, approved items, purchase price references and BOMs Purchase Manager; stock Stores and
    # Purchase Manager. Reading uses the existing permissions of the data (sales.read, procurement.read, customer.ar_view,
    # sales.cost_view).
    "masterdata.customer_write": {"sales_head"},
    "masterdata.credit_write": {"finance"},
    "masterdata.item_write": {"purchase_manager", "sales_head"},
    "masterdata.supplier_write": {"purchase_manager"},
    "masterdata.inventory_write": {"stores", "purchase_manager"},
    "masterdata.price_write": {"finance"},
    "masterdata.purchase_price_write": {"purchase_manager"},
    "masterdata.fx_write": {"finance"},
    "masterdata.bom_write": {"purchase_manager"},
    "masterdata.routing_write": {"finance"},
}
for _roles in PERMISSIONS.values():  # ADR-025: the administrator can do everything, in every module
    _roles.add(ADMIN_ROLE)


ROLES: frozenset[str] = frozenset().union(*PERMISSIONS.values())


def is_admin(roles: list[str] | None) -> bool:
    return ADMIN_ROLE in (roles or [])


def has_perm(roles: list[str], perm: str) -> bool:
    return bool(set(roles) & PERMISSIONS.get(perm, set()))
