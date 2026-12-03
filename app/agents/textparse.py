"""Shared deterministic text helpers used by the fixture extractors and by grounding checks."""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_D1 = re.compile(r"\b(\d{1,2})[\s\-/.]*(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[\s\-/.,]*(\d{4})\b", re.I)
_D2 = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_D3 = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
_D4 = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+(\d{1,2}),?\s+(\d{4})\b", re.I)


def find_dates(text: str) -> list[tuple[int, date]]:
    """[(position, date)] for every recognisable date in text."""
    out = []
    for m in _D1.finditer(text):
        try:
            out.append((m.start(), date(int(m.group(3)), MONTHS[m.group(2).lower()[:3]], int(m.group(1)))))
        except ValueError:
            pass
    for m in _D4.finditer(text):
        try:
            out.append((m.start(), date(int(m.group(3)), MONTHS[m.group(1).lower()[:3]], int(m.group(2)))))
        except ValueError:
            pass
    for m in _D2.finditer(text):
        try:
            out.append((m.start(), date(int(m.group(1)), int(m.group(2)), int(m.group(3)))))
        except ValueError:
            pass
    for m in _D3.finditer(text):
        try:
            out.append((m.start(), date(int(m.group(3)), int(m.group(2)), int(m.group(1)))))  # dd/mm/yyyy (India)
        except ValueError:
            pass
    return sorted(out)


def date_after(text: str, patterns: list[str], window: int = 60) -> date | None:
    low = text.lower()
    dates = find_dates(text)
    for p in patterns:
        for m in re.finditer(p, low):
            for pos, d in dates:
                if m.end() <= pos <= m.end() + window:
                    return d
    return None


def dates_in(text: str) -> set[date]:
    return {d for _, d in find_dates(text)}


def num(s: str | None) -> Decimal | None:
    if s is None:
        return None
    try:
        return Decimal(s.replace(",", "").strip())
    except Exception:  # noqa: BLE001
        return None


def money_after(text: str, labels: list[str], window: int = 40) -> Decimal | None:
    for lab in labels:
        m = re.search(lab + r"[^\d\n]{0," + str(window) + r"}?(\d[\d,]*(?:\.\d+)?)", text, re.I)
        if m:
            return num(m.group(1))
    return None
