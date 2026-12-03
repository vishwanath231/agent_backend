"""Tool registry entries (Ch 15). Each tool is a narrow, typed function over one table/service.

Registered here: the read tools the model may be offered (kind=LLM, read-only) and the code tools
used by deterministic handlers. EXEC tools (mail send, ERP writes) are registered with
kind=EXEC so that tools.call() refuses any caller other than the execution service.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import matching
from app.agents.procurement import service as psvc
from app.core.errors import ToolError
from app.models.master import Item
from app.models.platform import ConversationThread, MailMessage
from app.models.sales import Customer, Quotation
from app.platform import policies
from app.platform.tools import Effect, Retry, ToolKind, tool

SALES = {"AG-02"}
PROC = {"AG-04"}
BOTH = {"AG-02", "AG-04"}


@tool("TL-PL-03", "mail.thread.get", ToolKind.LLM, Effect.READ, BOTH, timeout_s=10)
def mail_thread_get(db: Session, thread_id: str) -> dict:
    t = db.get(ConversationThread, thread_id)
    if t is None:
        raise ToolError("thread not found", code="NOT_FOUND")
    msgs = db.execute(select(MailMessage).where(MailMessage.thread_id == thread_id).order_by(MailMessage.received_at)).scalars()
    return {"thread_id": t.id, "messages": [{"from": m.from_addr, "subject": m.subject, "body": m.body_text[:4000],
                                             "direction": m.direction} for m in msgs]}


@tool("TL-SA-01", "crm.customer.find", ToolKind.LLM, Effect.READ, SALES, timeout_s=10, retry=Retry(attempts=3))
def customer_find(db: Session, gstin: str | None = None, email: str | None = None, phone: str | None = None, name: str | None = None) -> dict:
    c, method, conf = matching.match_customer(db, gstin=gstin, email=email, phone=phone, name=name)
    return {"customer_id": c.id if c else None, "name": c.name if c else None, "method": method, "confidence": str(conf)}


@tool("TL-SA-02", "crm.customer.history.get", ToolKind.LLM, Effect.READ, SALES, timeout_s=10)
def customer_history(db: Session, customer_id: str) -> dict:
    if db.get(Customer, customer_id) is None:
        raise ToolError("customer not found", code="NOT_FOUND")
    qs = db.execute(select(Quotation).where(Quotation.customer_id == customer_id).order_by(Quotation.created_at.desc()).limit(10)).scalars()
    return {"quotations": [{"id": q.id, "status": q.status, "grand_total": str(q.grand_total)} for q in qs]}


@tool("TL-SA-05", "items.search", ToolKind.LLM, Effect.READ, SALES, timeout_s=10)
def items_search(db: Session, text: str, code: str | None = None, drawing_refs: list[str] | None = None) -> dict:
    it, conf, method = matching.match_item(db, code=code, text=text, drawing_refs=drawing_refs or [])
    return {"item_id": it.id if it else None, "confidence": str(conf), "method": method}


@tool("TL-SA-06", "items.get", ToolKind.LLM, Effect.READ, BOTH, timeout_s=10)
def items_get(db: Session, item_id: str) -> dict:
    it = db.get(Item, item_id)
    if it is None:
        raise ToolError("item not found", code="ITEM_NOT_FOUND")
    return {"item_id": it.id, "description": it.description, "uom": it.uom, "spec": it.spec}


@tool("TL-SA-11", "policy.quote_checks.run", ToolKind.CODE, Effect.READ, SALES)
def quote_checks(db: Session, quotation_id: str) -> dict:
    from app.agents.sales import service

    return service.policy_checks(db, db.get(Quotation, quotation_id))


@tool("TL-PR-01", "suppliers.approved.list", ToolKind.LLM, Effect.READ, PROC, timeout_s=10, retry=Retry(attempts=3))
def suppliers_approved(db: Session, item_id: str) -> dict:
    data = psvc.supplier_lookup(db, item_id)
    return {"item_id": item_id, "suppliers": [s for s in data["suppliers"] if s["approved"]], "flags": data["list_flags"]}


@tool("TL-PR-02", "suppliers.performance.get", ToolKind.LLM, Effect.READ, PROC, timeout_s=10)
def supplier_perf(db: Session, supplier_id: str) -> dict:
    p = psvc.compute_performance(db, supplier_id)
    return {"supplier_id": supplier_id, "otd_pct": str(p.otd_pct) if p.otd_pct is not None else None, "basis": f"{p.on_time}/{p.due}",
            "incidents_12m": p.incidents_12m}


@tool("TL-PR-03", "purchase.history.get", ToolKind.LLM, Effect.READ, PROC, timeout_s=10)
def purchase_history(db: Session, supplier_id: str, item_id: str) -> dict:
    lp = psvc.last_price(db, supplier_id, item_id)
    return {"last_po": lp.po_ref if lp else None, "last_price": str(lp.unit_price) if lp else None,
            "date": lp.po_date.isoformat() if lp else None}


@tool("TL-PR-09", "fx.rate.get", ToolKind.CODE, Effect.READ, PROC)
def fx_rate(db: Session, currency: str, on: str) -> dict:
    from datetime import date

    r = psvc.fx_rate(db, currency, date.fromisoformat(on))
    if r is None:
        raise ToolError("no dated rate", code="RATE_UNAVAILABLE")
    return {"currency": currency, "rate": str(r.rate_to_inr), "date": r.rate_date.isoformat(), "source": r.source}


@tool("TL-PR-11", "suppliers.score", ToolKind.CODE, Effect.READ, PROC)
def suppliers_score(db: Session) -> dict:
    return {"weights": policies.get(db, "scoring_weights")}


@tool("TL-PL-04", "mail.messages.send", ToolKind.EXEC, Effect.WRITE_EXTERNAL, BOTH, timeout_s=30)
def mail_send_exec(db: Session, **kwargs) -> dict:
    raise ToolError("use app.platform.execution.execute_send", code="TOOL_NOT_ALLOWED")


@tool("TL-PR-14", "erp.po.create", ToolKind.EXEC, Effect.WRITE_EXTERNAL, PROC, timeout_s=30)
def erp_po_create(db: Session, **kwargs) -> dict:
    raise ToolError("live ERP adapter not configured (DP-01/DP-02); fixture mode records a simulated reference", code="ERP_UNAVAILABLE")
