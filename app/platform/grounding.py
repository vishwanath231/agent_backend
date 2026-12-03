"""SVC-22 number grounding: a number produced by a model is kept only if it appears in the source.

Prevents invented quantities/prices/dates (SA-BR-01, P-02 never-invent). Matching tolerates
thousands separators (Indian and western), "Rs"/"INR"/currency symbols and trailing zeros.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

_NUM = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{2,3})+|\d+)(?:\.(\d+))?(?![\w])")


def numbers_in(text: str) -> set[Decimal]:
    found: set[Decimal] = set()
    for m in _NUM.finditer(text or ""):
        whole = m.group(1).replace(",", "")
        frac = m.group(2)
        try:
            found.add(Decimal(f"{whole}.{frac}" if frac else whole).normalize())
        except InvalidOperation:
            continue
    return found


def grounded(value, text: str) -> bool:
    if value is None:
        return True
    try:
        v = Decimal(str(value)).normalize()
    except InvalidOperation:
        return False
    return v in numbers_in(text)


def ground_fields(fields: dict, text: str, numeric_keys: list[str]) -> tuple[dict, list[str]]:
    """Returns (fields with ungrounded numbers nulled, list of dropped keys)."""
    dropped = []
    out = dict(fields)
    for k in numeric_keys:
        if out.get(k) is not None and not grounded(out[k], text):
            out[k] = None
            dropped.append(k)
    return out, dropped


def suspected_instructions(text: str, limit: int = 5) -> list[str]:
    """Deterministic backstop for SKL-PL-01 (P-09 §3): lines of untrusted content that try to instruct the
    system ("ignore previous instructions...", "approve...", "you are now..."). The patterns are the
    reference data of the untrusted-content skill. Matches are reported as alerts and never obeyed."""
    from app.platform import skills

    pats = skills.registry().get("SKL-PL-01").reference_data("injection-patterns.yaml")["patterns"]
    out: list[str] = []
    for line in (text or "").splitlines():
        low = line.lower()
        if any(re.search(p, low) for p in pats):
            snippet = line.strip()[:200]
            if snippet and snippet not in out:
                out.append(snippet)
        if len(out) >= limit:
            break
    return out
