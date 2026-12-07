"""SQ-0 interim fail-safe review guard for supplier quotations (PROPOSED design, approved 04-Dec-2026:
docs/architecture/supplier-quotation-enhancement-design.md §7).

The SKL-PR-02 v2 contract carries one item and no discount, packing, slab or shared-charge fields. Where the source
document states such terms, the extracted values cannot be trusted for comparison, so the quotation is held for human
review and is never scored, ranked or recommended. The guard is deterministic (keyword and value checks, no model) and
invents no commercial rule: it never applies a discount, allocates a charge or converts a unit. It only decides
"comparable as extracted" vs "needs review".

Reasons are stored in the existing `supplier_quotations.conflicts` list (no migration):
    {"field", "values", "note", "code", "blocking", "guard", "locator", "fingerprint",
     ["resolved": {...}], ["void_resolutions": [...]], ["carried": true]}

SQ0/2 (05-Dec-2026, owner-approved hardening of KL-01):
- A raised blocking reason is sticky: it stays on the quotation until it is resolved, even when a later re-check would no
  longer derive it (for example after a reviewer edits the quantity or the unit). Only a new supplier quotation
  (supersede) starts from a fresh assessment.
- A reason is resolved only with corrected commercial evidence (PATCH .../supplier-quotations/{id} `resolve` + `evidence`):
  an uploaded document that is not the quotation's own source, the corrected values the reason's code requires
  (REQUIRED_CORRECTIONS), each corrected number found in that document, and a reasoned note. A note alone is refused.
- A resolution is bound to a hash of the quotation's commercial values (`values_hash`). Any later change of those values
  voids it (kept under `void_resolutions` and audited) and the quotation is blocked again. Note-only resolutions recorded
  before SQ0/2 are void.
- Authorised exclusion of a quotation from a comparison is business decision Q-14 (not approved): not available.

Known limits (keyword detection): see supplier-quotation-enhancement-design.md §7.1. False positives only cost a review.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

GUARD = "SQ0/2"

DISCOUNT = "DISCOUNT_UNSUPPORTED"
SHARED = "SHARED_CHARGE_UNALLOCATED"
UOM = "UOM_MISMATCH"
QTY = "QTY_BASIS_MISMATCH"
CHARGE = "CHARGE_UNCLASSIFIED"
MULTI = "MULTI_LINE_DOCUMENT"  # informational: the item line was selected from several priced lines

NOTES = {
    DISCOUNT: "the document states a discount or rebate; the v2 contract cannot carry it, so the extracted price may not be the "
              "price payable - review and enter the net values, or resolve with a reason",
    SHARED: "a charge applies to several lines (or its scope is not stated) on a multi-line document; no allocation rule is "
            "approved, so landed cost cannot be computed - review",
    UOM: "the price or quantity is stated in a unit other than the RFQ unit; no approved conversion factor exists - review",
    QTY: "the offer is for a different quantity, has a minimum order quantity or quantity price slabs; the comparison basis "
         "(RFQ quantity) is not what was priced - review",
    CHARGE: "a commercial charge is stated that the extracted values do not capture (not quantified, a percentage, or more "
            "kinds than the contract holds) - review",
    MULTI: "the document quotes several priced lines; the RFQ item's line was selected - verify the line on review",
}

_NUM = r"\d[\d,]*(?:\.\d+)?"
_ZERO_WORDS = r"(?:nil|none|n\.?\s?a\.?|not\s+applicable|free|no\s+charges?|incl\w*|inclusive|borne\s+by\s+us|0+(?:\.0+)?\s*%?(?![\d.,]*[1-9]))"
_UNQUANTIFIED = r"\b(?:extra|at\s+actuals?|to\s+pay|as\s+applicable|additional|on\s+actuals?|chargeable)\b"
_TAX = r"\b(?:gst|igst|cgst|sgst|utgst|vat|tcs|tds|tax(?:es)?|cess)\b"

_DISCOUNT_RE = re.compile(
    r"\b(?:discount|rebate)s?\b"
    r"|\bdisc\.?\s*(?:[:@=-]\s*)?" + _NUM + r"\s*%"
    r"|\b(?:trade|cash|special|spl|addl|additional|volume|quantity|qty|early[\s-]payment|prompt[\s-]payment)\.?\s+disc(?:ount)?\b"
    r"|\bless\s*[:@=-]?\s*" + _NUM + r"\s*%", re.I)
_DISCOUNT_ZERO_RE = re.compile(
    r"\b(?:no|without|nil)\s+(?:\w+\s+)?(?:discount|rebate|disc)\b"
    r"|(?:discount|rebate|disc\.?)\s*(?:[:@=-]\s*)?" + _ZERO_WORDS + r"(?:\b|$)", re.I)

CHARGE_KINDS: dict[str, re.Pattern] = {
    "freight": re.compile(r"\b(?:freight|transport(?:ation)?|cartage|delivery\s+charges?)\b", re.I),
    "packing": re.compile(r"\b(?:packing|p\s*&\s*f|p\s+and\s+f|forwarding)\b", re.I),
    "insurance": re.compile(r"\binsurance\b", re.I),
    "handling": re.compile(r"\b(?:loading|unloading|handling)\b", re.I),
    "other": re.compile(r"\b(?:other|misc\w*|\w+)\s+charges?\b", re.I),
}
_SHARED_RE = re.compile(r"\b(?:all\s+(?:lines|items)|whole\s+order|entire\s+order|total\s+order|per\s+order|for\s+the\s+order|"
                        r"overall|lump\s*-?\s*sum|order\s+level|common\s+to)\b", re.I)
_QTY_TEXT_RE = re.compile(r"\b(?:moq|minimum\s+(?:order|qty|quantity|lot)|price\s+(?:break|slab)s?|slabs?|"
                          r"(?:for|on)\s+(?:orders?|qty|quantit(?:y|ies))\s+(?:above|over|of|upto|up\s+to|below|between)|"
                          r"and\s+above|or\s+more|onwards)\b"
                          r"|" + _NUM + r"\s*(?:-|to)\s*" + _NUM + r"\s*(?:kgs?|mt|tons?|tonnes?|nos?|pcs?)\b", re.I)

UNITS = {
    "kg": "kg", "kgs": "kg", "kilo": "kg", "kilos": "kg", "kilogram": "kg", "kilograms": "kg",
    "mt": "t", "t": "t", "ton": "t", "tons": "t", "tonne": "t", "tonnes": "t",
    "g": "g", "gm": "g", "gms": "g", "gram": "g", "grams": "g",
    "pc": "pcs", "pcs": "pcs", "no": "pcs", "nos": "pcs", "piece": "pcs", "pieces": "pcs", "ea": "pcs", "each": "pcs",
    "unit": "pcs", "units": "pcs",
    "m": "m", "mtr": "m", "mtrs": "m", "meter": "m", "meters": "m", "metre": "m", "metres": "m",
    "l": "l", "ltr": "l", "ltrs": "l", "litre": "l", "litres": "l", "liter": "l", "liters": "l",
}
_UNIT_ALT = "|".join(sorted((re.escape(u) for u in UNITS), key=len, reverse=True))
_PRICE_UNIT_RE = re.compile(r"\d\s*(?:/-)?\s*(?:per|/)\s*(" + _UNIT_ALT + r")\b", re.I)
_QTY_WITH_UNIT_RE = re.compile(_NUM + r"\s*(?:kgs?|mt|nos?|pcs?|pieces?|tons?|tonnes?|units?|mtrs?)\b", re.I)


def norm_unit(u: str | None) -> str | None:
    if not u:
        return None
    return UNITS.get(u.strip().lower().rstrip("."), u.strip().lower())


# ------------------------------------------------------------------ source text
def source_lines(source_type: str, content: str, body: str | None = None) -> list[tuple[str, str]]:
    """(locator, text) per document line. Excel cells ('Sheet!A1\\tvalue') are regrouped into rows."""
    out: list[tuple[str, str]] = []
    if source_type == "xlsx":
        rows: dict[tuple[str, int], list[tuple[str, str, str]]] = {}
        for ln in content.splitlines():
            if "\t" not in ln:
                continue
            loc, val = ln.split("\t", 1)
            m = re.match(r"^(.*)!([A-Z]+)(\d+)$", loc)
            if not m:
                continue
            rows.setdefault((m.group(1), int(m.group(3))), []).append((m.group(2), loc, val))
        for (_, _), cells in sorted(rows.items()):
            cells.sort(key=lambda c: (len(c[0]), c[0]))
            out.append((cells[0][1], " | ".join(c[2] for c in cells)))
    else:
        page = "body" if source_type == "email" else "page 1"
        for ln in content.splitlines():
            pm = re.match(r"^--- page (\d+) ---$", ln.strip())
            if pm:
                page = f"page {pm.group(1)}"
                continue
            if ln.strip():
                out.append((page, ln.strip()))
    if body and source_type != "email":
        out += [("body", ln.strip()) for ln in body.splitlines() if ln.strip()]
    return out


_QUOTE_PREFIX_RE = re.compile(r"^\s*(?:>\s*)+")
_OUR_LINE_MIN = 25  # an unprefixed line is taken as ours only when this long: a short supplier line never matches by chance


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def our_text(db: Session, sq) -> str:
    """Normalised text of the messages WE sent in the quotation's thread (RFQ, reminders), for drop_our_lines."""
    from app.models.platform import MailMessage

    msg = db.get(MailMessage, sq.source_message_id) if sq.source_message_id else None
    if msg is None or not msg.thread_id:
        return ""
    sent = db.execute(select(MailMessage.body_text).where(MailMessage.thread_id == msg.thread_id,
                                                          MailMessage.direction == "out")).scalars()
    return " \n ".join(_norm(b) for b in sent if b)


def drop_our_lines(text: str, ours: str) -> str:
    """The supplier e-mail without the lines that repeat our own sent text. A reply quotes the RFQ, and its request
    "Please state unit price, freight, taxes, other charges" is ours, not a supplier charge (production 06/07-Dec-2026:
    every RFQ reply was blocked with CHARGE_UNCLASSIFIED on that quoted line). Fail-safe: only text that occurs
    verbatim (whitespace-normalised, so re-wrapped quotes match) in a message we sent is dropped; every line the supplier
    wrote, inline answers under the quote included, is still assessed."""
    out = []
    for ln in text.splitlines():
        quoted = bool(_QUOTE_PREFIX_RE.match(ln)) and ln.strip().startswith(">")
        core = _norm(_QUOTE_PREFIX_RE.sub("", ln))
        if core and core in ours and (quoted or len(core) >= _OUR_LINE_MIN):
            continue
        out.append(ln)
    return "\n".join(out)


def source_of(db: Session, sq) -> tuple[str, str, str | None]:
    """Rebuild the guard input of a stored quotation from its source message / attachment (deterministic, no model)."""
    from app.models.platform import MailMessage
    from app.platform import artifacts, documents

    msg = db.get(MailMessage, sq.source_message_id) if sq.source_message_id else None
    body = msg.body_text if msg else None
    if sq.source_artifact_id:
        try:
            art, data = artifacts.read(db, sq.source_artifact_id)
            if sq.source_type == "xlsx":
                return "xlsx", "\n".join(f"{loc}\t{v}" for loc, v in documents.xlsx_cells(data)), body
            if sq.source_type == "pdf":
                return "pdf", "\n".join(f"--- page {n} ---\n{p}" for n, p in enumerate(documents.pdf_text(data), 1)), body
        except Exception:  # noqa: BLE001 - an unreadable source is itself a reason for review
            return "unreadable", "", body
    return "email", body or "", None


# ------------------------------------------------------------------ assessment (pure)
def _amounts(text: str) -> list[Decimal]:
    out = []
    for m in re.finditer(r"(?<![\d.,])(" + _NUM + r")(?!\s*%)(?![\d.,]*\d)", text):
        if re.match(r"\s*%", text[m.end():]):
            continue
        try:
            out.append(Decimal(m.group(1).replace(",", "")))
        except InvalidOperation:
            continue
    return out


def _priced_lines(source_type: str, lines: list[tuple[str, str]]) -> list[str]:
    """Texts of the document lines that carry a quantity and a price (a line table)."""
    if source_type == "xlsx":
        header = next((i for i, (_, t) in enumerate(lines) if re.search(r"\b(rate|unit\s*price|price|amount)\b", t, re.I)
                       and " | " in t), None)
        if header is None:
            return []
        out = []
        for _, t in lines[header + 1:]:
            cells = [c.strip() for c in t.split(" | ")]
            nums = [c for c in cells if re.fullmatch(_NUM, c.replace(" ", ""))]
            if len(cells) >= 3 and len(nums) >= 2 and re.search(r"[A-Za-z]", cells[0]):
                out.append(t)
        return out
    return [t for _, t in lines if _QTY_WITH_UNIT_RE.search(t)
            and re.search(r"(?:@|\bx\b|\bat\b|\brate\b|per\s+\w+)\s*(?:rs\.?|inr|₹)?\s*\d", t, re.I)
            and not re.match(r"^\s*(?:qty|quantity)\b", t, re.I)]


def _item_tokens(item_text: str | None, priced_texts: list[str]) -> set[str]:
    """Words of the RFQ item that identify its line: on a line table, only words found in exactly one priced line."""
    toks = {w for w in re.findall(r"[a-z0-9][a-z0-9\-]{2,}", (item_text or "").lower())}
    if len(priced_texts) >= 2:  # 'aluminium' on every line does not identify the item; 'billet' on one line does
        low = [t.lower() for t in priced_texts]
        toks = {w for w in toks if sum(1 for t in low if w in t) == 1}
    return toks


def _reason(code: str, field: str, loc: str, evidence: str, blocking: bool = True) -> dict:
    ev = evidence.strip()[:160]
    fp = hashlib.sha256(f"{code}|{ev.lower()}".encode()).hexdigest()[:16]
    return {"field": field, "values": [ev], "note": NOTES[code], "code": code, "blocking": blocking, "guard": GUARD,
            "locator": loc, "fingerprint": fp}


def assess(*, source_type: str, content: str, body: str | None, qty, uom: str | None, freight, other_charges,
           rfq_qty, rfq_uom: str | None, item_text: str | None, missing_fields: list[str] | None = None) -> list[dict]:
    """All guard reasons for one quotation (blocking and informational). Pure function of the source and the values."""
    reasons: list[dict] = []
    if source_type == "unreadable":
        return [_reason(CHARGE, "source", "source", "source document could not be re-read for revalidation")]
    lines = source_lines(source_type, content, body)
    priced_texts = _priced_lines(source_type, lines)
    priced = len(priced_texts)
    multi = priced >= 2 or "line_item" in (missing_fields or [])
    tokens = _item_tokens(item_text, priced_texts)

    # D-2 discounts
    for loc, t in lines:
        if _DISCOUNT_RE.search(t) and not _DISCOUNT_ZERO_RE.search(t):
            reasons.append(_reason(DISCOUNT, "unit_price", loc, t))

    # D-1 / D-5 charges
    captured = {"freight": Decimal(str(freight)) if freight is not None else None,
                "other": Decimal(str(other_charges)) if other_charges is not None else None}
    non_freight_kinds: list[tuple[str, str, str]] = []
    for loc, t in lines:
        if re.search(_TAX, t, re.I) and not CHARGE_KINDS["freight"].search(t) and not CHARGE_KINDS["packing"].search(t):
            continue
        kind = next((k for k, rx in CHARGE_KINDS.items() if rx.search(t)), None)
        if kind is None or _DISCOUNT_RE.search(t):
            continue
        if kind == "other" and not re.search(r"\bcharges?\b", t, re.I):
            continue
        label_and_rest = t
        if re.search(r"(?:[:=|-]|\b(?:is|are))\s*" + _ZERO_WORDS + r"\s*(?:$|[.,;)|])", label_and_rest, re.I) or \
           re.search(r"\b(?:free|no)\s+(?:of\s+)?(?:freight|packing|insurance|charges?)\b", label_and_rest, re.I) or \
           re.search(r"\b(?:incl\w*|inclusive)\b", label_and_rest, re.I):
            continue  # zero / included
        amounts = _amounts(t)
        pct = re.search(_NUM + r"\s*%", t)
        if multi:
            specific = any(tok in t.lower() for tok in tokens)
            if _SHARED_RE.search(t) or not specific:
                reasons.append(_reason(SHARED, "freight" if kind == "freight" else "other_charges", loc, t))
                continue
        if pct or re.search(_UNQUANTIFIED, t, re.I) or not amounts:
            reasons.append(_reason(CHARGE, "freight" if kind == "freight" else "other_charges", loc, t))
            continue
        slot = "freight" if kind == "freight" else "other"
        if slot == "other":
            non_freight_kinds.append((kind, loc, t))
        if captured[slot] is None or all(a != captured[slot] for a in amounts):
            reasons.append(_reason(CHARGE, "freight" if slot == "freight" else "other_charges", loc, t))
    if len({k for k, _, _ in non_freight_kinds}) > 1:
        for _, loc, t in non_freight_kinds:
            r = _reason(CHARGE, "other_charges", loc, t)
            if not any(x["fingerprint"] == r["fingerprint"] for x in reasons):
                reasons.append(r)

    # D-3 UoM
    ru = norm_unit(rfq_uom)
    if ru and uom and norm_unit(uom) != ru:
        reasons.append(_reason(UOM, "uom", "extracted", f"quoted unit '{uom}' vs RFQ unit '{rfq_uom}'"))
    if ru:
        for loc, t in lines:
            for m in _PRICE_UNIT_RE.finditer(t):
                if norm_unit(m.group(1)) != ru:
                    reasons.append(_reason(UOM, "unit_price", loc, t))
                    break

    # D-4 quantity / pricing basis
    try:
        if qty is not None and rfq_qty is not None and Decimal(str(qty)) != Decimal(str(rfq_qty)):
            reasons.append(_reason(QTY, "qty", "extracted", f"quoted quantity {qty} vs RFQ quantity {rfq_qty}"))
    except InvalidOperation:
        pass
    for loc, t in lines:
        if _QTY_TEXT_RE.search(t):
            reasons.append(_reason(QTY, "qty", loc, t))

    if multi:
        reasons.append(_reason(MULTI, "unit_price", "document", f"{max(priced, 2)} priced lines", blocking=False))
    seen, out = set(), []
    for r in reasons:  # one reason per code + evidence
        if r["fingerprint"] not in seen:
            seen.add(r["fingerprint"])
            out.append(r)
    return out


# ------------------------------------------------------------------ persistence helpers
def is_guard(c: dict) -> bool:
    return isinstance(c, dict) and c.get("guard", "").startswith("SQ0")


def unresolved_blocking(conflicts: list | None) -> list[dict]:
    return [c for c in conflicts or [] if is_guard(c) and c.get("blocking") and not c.get("resolved")]


# The commercial values a resolution is bound to. Changing any of them after a resolution voids it.
COMMERCIAL_FIELDS = ("unit_price", "qty", "uom", "currency", "freight", "other_charges", "tax_amount", "total")
NUMERIC_FIELDS = ("unit_price", "qty", "freight", "other_charges", "tax_amount", "total")

# What a reviewer must correct, per reason code, when resolving it with evidence (fields of the review PATCH).
# The guard invents no commercial rule: the corrected values come from the supplier's own written evidence.
REQUIRED_CORRECTIONS: dict[str, tuple[str, ...]] = {
    DISCOUNT: ("unit_price",),  # the net price payable, as stated by the supplier
    UOM: ("uom", "unit_price"),  # price restated by the supplier in the RFQ unit (no conversion factor is approved, Q-10)
    QTY: ("qty", "unit_price"),  # price restated by the supplier for the RFQ quantity (Q-6)
}


def required_corrections(reason: dict) -> tuple[str, ...]:
    """Fields a resolution of this reason must correct. Charge reasons need the charge field they concern."""
    code = reason.get("code")
    if code in REQUIRED_CORRECTIONS:
        return REQUIRED_CORRECTIONS[code]
    if code in (SHARED, CHARGE):
        f = reason.get("field")
        return (f,) if f in ("freight", "other_charges") else ("unit_price", "total")
    return ("unit_price",)


def _canon(v) -> str:
    if v is None:
        return ""
    try:
        return str(Decimal(str(v)).normalize())
    except InvalidOperation:
        return str(v).strip().lower()


def values_hash(sq) -> str:
    """SHA-256 over the quotation's commercial values (normalised). Works on a model row or a dict."""
    def get(k):
        return sq.get(k) if isinstance(sq, dict) else getattr(sq, k, None)
    return hashlib.sha256("|".join(f"{k}={_canon(get(k))}" for k in COMMERCIAL_FIELDS).encode()).hexdigest()


def resolution_valid(res: dict | None, vhash: str) -> bool:
    """A resolution counts only if it carries corrected evidence and the values are unchanged since."""
    return bool(isinstance(res, dict) and res.get("kind") == "corrected_evidence"
                and (res.get("evidence") or {}).get("artifact_id") and res.get("values_hash") == vhash)


def _void_reason(res: dict, vhash: str) -> str:
    if res.get("kind") != "corrected_evidence" or not (res.get("evidence") or {}).get("artifact_id"):
        return "resolution without corrected commercial evidence is not accepted (SQ0/2)"
    return "commercial values changed after the resolution"


def _assess_sq(db: Session, sq, source: tuple[str, str, str | None] | None = None) -> list[dict]:
    from app.models.master import Item
    from app.models.procurement import Rfq

    rfq = db.get(Rfq, sq.rfq_id) if sq.rfq_id else None
    item = db.get(Item, rfq.item_id) if rfq and rfq.item_id else None
    stype, content, body = source or source_of(db, sq)
    ours = our_text(db, sq)
    if ours:  # a reply quotes our RFQ ("Please state unit price, freight, ..."): our words raise no supplier reasons
        body = drop_our_lines(body, ours) if body else body
        if stype == "email":
            content = drop_our_lines(content, ours)
    return assess(source_type=stype, content=content, body=body, qty=sq.qty, uom=sq.uom, freight=sq.freight,
                  other_charges=sq.other_charges, rfq_qty=rfq.qty if rfq else None, rfq_uom=rfq.uom if rfq else None,
                  item_text=" ".join(x for x in [item.id if item else None, item.description if item else None] if x),
                  missing_fields=sq.missing_fields)


def merge(old: list | None, fresh: list[dict], vhash: str | None = None) -> list[dict]:
    """Non-guard conflicts kept. Guard reasons = the fresh set plus every earlier BLOCKING reason not derived again
    (sticky, marked `carried`). A stored resolution stays on the reason with the same fingerprint only while it is valid
    for `vhash` (None = keep as is); otherwise it moves to `void_resolutions`. History is never dropped. Pure function."""
    old = old or []
    prior = {c["fingerprint"]: c for c in old if is_guard(c) and c.get("fingerprint")}
    kept = [c for c in old if not is_guard(c)]
    out: list[dict] = []
    seen = set()
    for r in fresh:
        seen.add(r["fingerprint"])
        out.append(dict(r))
    for fp, c in prior.items():  # sticky: a blocking reason raised once is never dropped silently
        if fp not in seen and c.get("blocking"):
            out.append({k: v for k, v in c.items() if k not in ("resolved", "void_resolutions")} | {"carried": True})
    for r in out:
        p = prior.get(r["fingerprint"], {})
        voids = list(p.get("void_resolutions") or [])
        res = p.get("resolved")
        if res:
            if vhash is None or resolution_valid(res, vhash):
                r["resolved"] = res
            else:
                voids.append({**res, "voided": _void_reason(res, vhash)})
        if voids:
            r["void_resolutions"] = voids
    return kept + out


def check(db: Session, sq) -> list[dict]:
    """Read-only revalidation: unresolved blocking reasons of the quotation as it stands now. Never mutates."""
    return unresolved_blocking(merge(sq.conflicts, _assess_sq(db, sq), values_hash(sq)))


def _void_count(conflicts: list | None) -> int:
    return sum(len(c.get("void_resolutions") or []) for c in conflicts or [] if is_guard(c))


def apply(db: Session, sq, actor: str, *, source: tuple[str, str, str | None] | None = None, why: str = "extraction") -> list[dict]:
    """Revalidate and store the guard reasons on the quotation. A newly blocked quotation goes to `conflict`, is audited
    and queued for human review. A voided resolution is audited. Returns the unresolved blocking reasons."""
    from app.platform import audit

    before = unresolved_blocking(sq.conflicts)
    voids_before = _void_count(sq.conflicts)
    sq.conflicts = merge(sq.conflicts, _assess_sq(db, sq, source), values_hash(sq))
    blocking = unresolved_blocking(sq.conflicts)
    if _void_count(sq.conflicts) > voids_before:
        audit.record(db, actor, "supplier_quotation.resolution_voided", "supplier_quotation", sq.id,
                     {"guard": GUARD, "why": why, "count": _void_count(sq.conflicts) - voids_before,
                      "open_codes": sorted({c["code"] for c in blocking}),
                      "reasons": sorted({v["voided"] for c in sq.conflicts if is_guard(c)
                                         for v in (c.get("void_resolutions") or [])})})
    new_codes = {c["fingerprint"] for c in blocking} - {c["fingerprint"] for c in before}
    if blocking and sq.status not in {"conflict", "parse_failed", "superseded"}:
        prev = sq.status
        sq.status = "conflict"
        if why not in {"extraction", "review"}:
            audit.record(db, actor, "supplier_quotation.revalidated", "supplier_quotation", sq.id,
                         {"guard": GUARD, "from": prev, "to": "conflict", "why": why,
                          "codes": sorted({c["code"] for c in blocking})})
    elif new_codes and why not in {"extraction", "review"}:
        audit.record(db, actor, "supplier_quotation.revalidated", "supplier_quotation", sq.id,
                     {"guard": GUARD, "status": sq.status, "why": why, "codes": sorted({c["code"] for c in blocking})})
    return blocking


# ------------------------------------------------------------------ resolution with corrected commercial evidence
EVIDENCE_TYPES = {".pdf": "pdf", ".xlsx": "xlsx", ".txt": "text", ".eml": "text"}
EVIDENCE_MAX_BYTES = 10 * 1024 * 1024


def evidence_text(filename: str, data: bytes) -> str:
    """Text of an uploaded evidence document (pdf with a text layer, xlsx, txt, eml). Raises Invalid when unreadable.
    The content is untrusted data: it is only searched for the corrected numbers, never interpreted."""
    from app.core.errors import Invalid, ToolError
    from app.platform import documents

    ext = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in (filename or "") else ""
    kind = EVIDENCE_TYPES.get(ext)
    if kind is None:
        raise Invalid(f"evidence must be one of {', '.join(sorted(EVIDENCE_TYPES))}", code="EVIDENCE_TYPE")
    if not data or len(data) > EVIDENCE_MAX_BYTES:
        raise Invalid("evidence is empty or larger than 10 MB", code="EVIDENCE_UNREADABLE")
    try:
        if kind == "pdf":
            text = "\n".join(documents.pdf_text(data))
        elif kind == "xlsx":
            text = "\n".join(f"{loc} {v}" for loc, v in documents.xlsx_cells(data))
        else:
            text = data.decode("utf-8", errors="replace")
    except ToolError as exc:
        raise Invalid(f"evidence could not be read: {exc}", code="EVIDENCE_UNREADABLE") from exc
    if not text.strip():
        raise Invalid("evidence has no readable text", code="EVIDENCE_UNREADABLE")
    return text


def _unit_in(text: str, unit: str | None) -> bool:
    want = norm_unit(unit)
    if not want:
        return False
    return any(norm_unit(m.group(0)) == want for m in re.finditer(r"\b(?:" + _UNIT_ALT + r")\b", text, re.I))


def validate_resolution(sq, fingerprints: list[str], corrected: dict, evidence: str, *, source_text: str,
                        evidence_sha: str, source_sha: str | None, rfq_qty, rfq_uom: str | None) -> list[dict]:
    """Checks a requested resolution before anything is stored. Returns the reasons to resolve. Raises Invalid with
    UNKNOWN_REASON, EVIDENCE_IS_SOURCE, CORRECTION_REQUIRED, CORRECTION_NOT_RFQ_BASIS or EVIDENCE_MISMATCH."""
    from app.core.errors import Invalid
    from app.platform.grounding import grounded

    by_fp = {c.get("fingerprint"): c for c in sq.conflicts or [] if is_guard(c) and c.get("blocking")}
    unknown = [f for f in fingerprints if f not in by_fp]
    if unknown:
        raise Invalid(f"unknown or non-blocking review reason(s): {unknown}", code="UNKNOWN_REASON")
    if (source_sha and evidence_sha == source_sha) or (source_text.strip() and evidence.strip() == source_text.strip()):
        raise Invalid("the evidence is the quotation's own source document; upload the supplier's corrected or "
                      "clarifying document", code="EVIDENCE_IS_SOURCE")
    reasons = [by_fp[f] for f in fingerprints]
    need = sorted({f for r in reasons for f in required_corrections(r)})
    missing = [f for f in need if corrected.get(f) in (None, "")]
    if missing:
        raise Invalid(f"resolving {codes(reasons)} needs corrected values for: {', '.join(missing)}",
                      code="CORRECTION_REQUIRED")
    if "uom" in need and norm_unit(corrected.get("uom")) != norm_unit(rfq_uom):
        raise Invalid(f"the corrected unit must be the RFQ unit '{rfq_uom}' (no conversion factor is approved, Q-10)",
                      code="CORRECTION_NOT_RFQ_BASIS")
    if "qty" in need and rfq_qty is not None:
        try:
            same = Decimal(str(corrected.get("qty"))) == Decimal(str(rfq_qty))
        except InvalidOperation:
            same = False
        if not same:
            raise Invalid(f"the corrected quantity must be the RFQ quantity {rfq_qty} (Q-6)", code="CORRECTION_NOT_RFQ_BASIS")
    not_found = []
    for k, v in corrected.items():  # every corrected number of a resolution must be stated in a document
        if k not in NUMERIC_FIELDS:
            continue
        if k in need:
            if not grounded(v, evidence):  # the values the reason concerns: in the new evidence
                not_found.append(k)
        elif not (grounded(v, evidence) or grounded(v, source_text)):  # other corrections: evidence or source
            not_found.append(k)
    if "uom" in need and not _unit_in(evidence, corrected.get("uom")):
        not_found.append("uom")
    if not_found:
        raise Invalid(f"corrected values not found in the evidence document: {', '.join(sorted(set(not_found)))}",
                      code="EVIDENCE_MISMATCH")
    return reasons


def resolve(sq, fingerprints: list[str], user_id: str, note: str, at: datetime, *, evidence: dict | None = None,
            corrected: dict | None = None) -> list[str]:
    """Mark guard reasons resolved with corrected commercial evidence. Call AFTER the corrected values are set on `sq`
    and validate_resolution() passed: the resolution is bound to the values as they are now. Returns the codes."""
    from app.core.errors import Invalid

    if len((note or "").strip()) < 5:
        raise Invalid("a resolution needs a reason (note of at least 5 characters)", code="REASON_REQUIRED")
    if not evidence or not evidence.get("artifact_id"):
        raise Invalid("a resolution needs corrected commercial evidence (upload the supplier's document); a note alone "
                      "is not accepted", code="EVIDENCE_REQUIRED")
    vhash = values_hash(sq)
    out = []
    new = []
    for c in sq.conflicts or []:
        if is_guard(c) and c.get("fingerprint") in fingerprints and c.get("blocking"):
            c = {**c, "resolved": {"kind": "corrected_evidence", "by": user_id, "at": at.isoformat(), "note": note.strip(),
                                   "evidence": evidence, "corrected": dict(corrected or {}), "values_hash": vhash,
                                   "guard": GUARD}}
            out.append(c["code"])
        new.append(c)
    sq.conflicts = new
    return out


def resolutions(sq) -> list[dict]:
    """Valid resolutions of a quotation, for approval packages (who resolved what, with which evidence)."""
    vh = values_hash(sq)
    return [{"code": c["code"], "by": c["resolved"].get("by"), "at": c["resolved"].get("at"),
             "note": c["resolved"].get("note"), "evidence": c["resolved"].get("evidence"),
             "corrected": c["resolved"].get("corrected")}
            for c in sq.conflicts or [] if is_guard(c) and c.get("resolved") and resolution_valid(c["resolved"], vh)]


def codes(reasons: list[dict]) -> str:
    return ", ".join(sorted({r["code"] for r in reasons}))
