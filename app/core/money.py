"""Decimal money helpers. ROUND_HALF_UP; money 2dp, unit price 4dp (spec 16.x)."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

TWO = Decimal("0.01")
FOUR = Decimal("0.0001")


def D(v: Any) -> Decimal:
    if v is None:
        raise ValueError("None is not a number")
    if isinstance(v, Decimal):
        return v
    if isinstance(v, float):
        v = repr(v)
    try:
        return Decimal(str(v).replace(",", "").strip())
    except InvalidOperation as exc:
        raise ValueError(f"not a number: {v!r}") from exc


def money(v: Any) -> Decimal:
    return D(v).quantize(TWO, rounding=ROUND_HALF_UP)


def unit_price(v: Any) -> Decimal:
    return D(v).quantize(FOUR, rounding=ROUND_HALF_UP)


def pct(v: Any, places: str = "0.01") -> Decimal:
    return D(v).quantize(Decimal(places), rounding=ROUND_HALF_UP)


def inr(v: Any) -> str:
    """Indian digit grouping: 311520 -> '3,11,520.00'."""
    q = money(v)
    neg = q < 0
    s = f"{abs(q):.2f}"
    whole, frac = s.split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{'-' if neg else ''}{whole}.{frac}"


def s(v: Decimal | None) -> str | None:
    """Serialise a Decimal for JSON without float drift."""
    return None if v is None else format(v, "f")
