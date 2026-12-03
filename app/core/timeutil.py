"""Time helpers. Store UTC; display IST; business days Mon-Sat (AS-16)."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))

_frozen: datetime | None = None


def now() -> datetime:
    """Timezone-aware UTC now. Tests may freeze it via freeze()."""
    return _frozen or datetime.now(timezone.utc)


def freeze(dt: datetime | None) -> None:
    global _frozen
    _frozen = dt


def today_ist() -> date:
    return now().astimezone(IST).date()


def aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def add_business_days(d: date, n: int) -> date:
    """Mon-Sat working week (AS-16)."""
    cur = d
    step = 1 if n >= 0 else -1
    left = abs(n)
    while left:
        cur += timedelta(days=step)
        if cur.weekday() != 6:
            left -= 1
    return cur


def in_send_window(dt: datetime | None = None) -> bool:
    """OQ-17 default: customer/supplier mail Mon-Sat 09:00-19:00 IST."""
    t = (dt or now()).astimezone(IST)
    return t.weekday() != 6 and 9 <= t.hour < 19
