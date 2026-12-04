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


_DAYS = {"Mon-Fri": 5, "Mon-Sat": 6, "Mon-Sun": 7}


def _open_intervals(cal: dict, frm: datetime):
    """Yield (start, end) working intervals in UTC from `frm` onward for a calendar {days, start, end} (IST hours)."""
    ndays, h0, h1 = _DAYS[cal["days"]], int(cal["start"]), int(cal["end"])
    d = frm.astimezone(IST).date()
    while True:
        if d.weekday() < ndays:
            s = datetime(d.year, d.month, d.day, h0, tzinfo=IST)
            e = datetime(d.year, d.month, d.day, 0, tzinfo=IST) + timedelta(hours=h1)
            if e > frm:
                yield max(s, frm).astimezone(timezone.utc), e.astimezone(timezone.utc)
        d += timedelta(days=1)


def add_working_seconds(start: datetime, seconds: float, cal: dict | None) -> datetime:
    """`start` + `seconds` of working time. `cal` None = no working-hours calendar configured: elapsed time."""
    start = aware(start)
    if cal is None:
        return start + timedelta(seconds=seconds)
    left = timedelta(seconds=seconds)
    for s, e in _open_intervals(cal, start):
        if s + left <= e:
            return s + left
        left -= e - s
    raise AssertionError("unreachable")


def working_seconds_between(a: datetime, b: datetime, cal: dict | None) -> float:
    """Working time from a to b (0 if b <= a). `cal` None = elapsed time."""
    a, b = aware(a), aware(b)
    if b <= a:
        return 0.0
    if cal is None:
        return (b - a).total_seconds()
    total = 0.0
    for s, e in _open_intervals(cal, a):
        if s >= b:
            break
        total += (min(e, b) - s).total_seconds()
    return total
