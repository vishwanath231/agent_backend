"""SVC-15 customer matcher cascade and SVC-20 item matcher (deterministic)."""
from __future__ import annotations

import difflib
import re
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.platform import masterdata as md
from app.models.master import Item
from app.models.procurement import Supplier
from app.models.sales import Customer, CustomerContact

PUBLIC_DOMAINS = {"gmail.com", "yahoo.com", "yahoo.co.in", "outlook.com", "hotmail.com", "rediffmail.com", "icloud.com", "proton.me"}


def _norm(s: str) -> str:
    s = re.sub(r"\b(pvt|private|ltd|limited|llp|inc|co)\b\.?", " ", s.lower())
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def match_customer(db: Session, *, gstin: str | None, email: str | None, phone: str | None, name: str | None) -> tuple[Customer | None, str | None, Decimal]:
    """Cascade GSTIN -> contact email -> phone -> non-public domain -> fuzzy name. Returns (customer, method, confidence)."""
    if gstin:
        c = db.execute(select(Customer).where(Customer.gstin == gstin, *md.where_usable(Customer))).scalar_one_or_none()
        if c:
            return c, "gstin", Decimal("0.99")
    if email:
        cc = db.execute(select(CustomerContact).where(CustomerContact.email == email.lower(), *md.where_usable(CustomerContact))).scalar_one_or_none()
        if cc and md.usable(db.get(Customer, cc.customer_id)):
            return db.get(Customer, cc.customer_id), "contact_email", Decimal("0.97")
    if phone:
        digits = re.sub(r"\D", "", phone)[-10:]
        if digits:
            for c in db.execute(select(Customer).where(Customer.phone.is_not(None), *md.where_usable(Customer))).scalars():
                if re.sub(r"\D", "", c.phone or "")[-10:] == digits:
                    return c, "phone", Decimal("0.9")
    if email and "@" in email:
        dom = email.split("@", 1)[1].lower()
        if dom not in PUBLIC_DOMAINS:
            c = db.execute(select(Customer).where(Customer.domain == dom, *md.where_usable(Customer))).scalar_one_or_none()
            if c:
                return c, "domain", Decimal("0.9")
    if name:
        best, score = None, 0.0
        for c in db.execute(select(Customer).where(*md.where_usable(Customer))).scalars():
            r = difflib.SequenceMatcher(None, _norm(name), _norm(c.name)).ratio()
            if r > score:
                best, score = c, r
        if best and score >= 0.85:
            return best, "fuzzy_name", Decimal(str(round(score * 0.9, 2)))
    return None, None, Decimal("0")


def match_supplier(db: Session, email: str) -> Supplier | None:
    email = email.lower()
    s = db.execute(select(Supplier).where(Supplier.email == email, *md.where_usable(Supplier))).scalar_one_or_none()
    if s:
        return s
    dom = email.split("@", 1)[1] if "@" in email else ""
    if dom and dom not in PUBLIC_DOMAINS:
        return db.execute(select(Supplier).where(Supplier.domain == dom, *md.where_usable(Supplier))).scalar_one_or_none()
    return None


def _tokens(s: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", s.lower()) if len(t) > 1}


def _vocabulary() -> dict:
    """Product synonym and alloy/temper vocabulary: reference data of skill SKL-SA-04 (item matching)."""
    from app.platform import skills

    return skills.registry().get("SKL-SA-04").reference_data("vocabulary.yaml")


def canonical_tokens(s: str, vocab: dict | None = None) -> set[str]:
    vocab = vocab if vocab is not None else _vocabulary()
    low = s.lower()
    for rule in vocab.get("rewrite", []):
        low = re.sub(rule["pattern"], rule["replace"], low)
    syn = {alt: canon for canon, alts in (vocab.get("synonyms") or {}).items() for alt in alts}
    return {syn.get(t, t) for t in _tokens(low)}


def match_item(db: Session, *, code: str | None, text: str, drawing_refs: list[str]) -> tuple[Item | None, Decimal, str]:
    """Returns (item, confidence, method). No match -> (None, 0, 'none'): SA-BR-01 no SKU -> no price."""
    if code:
        it = db.get(Item, code.upper())
        if md.usable(it):
            return it, Decimal("0.99"), "code"
    items = list(db.execute(select(Item).where(Item.active.is_(True), Item.item_type == "FG", *md.where_usable(Item))).scalars())
    for it in items:
        if it.drawing_ref and any(it.drawing_ref.lower() in d.lower() for d in drawing_refs):
            return it, Decimal("0.95"), "drawing_ref"
    low = text.lower()
    for it in items:
        if any(a.lower() in low for a in (it.aliases or [])):
            return it, Decimal("0.9"), "alias"
    best, score = None, 0.0
    vocab = _vocabulary()
    tt = canonical_tokens(text, vocab)
    for it in items:
        it_t = canonical_tokens(it.description, vocab)
        if not tt or not it_t:
            continue
        j = len(tt & it_t) / len(tt | it_t)
        if j > score:
            best, score = it, j
    if best and score >= 0.5:
        return best, Decimal(str(round(min(0.9, 0.5 + score / 2), 2))), "description"
    return None, Decimal("0"), "none"
