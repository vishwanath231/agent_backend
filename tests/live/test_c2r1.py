"""C2-R1 controlled live revalidation after the C2-D1 fix (SKL-PR-02 v2). Approved: stop at USD 0.15, ceiling USD 0.25
(temporary key). Synthetic data, test DB, simulated mail. Minimum calls; most important block first.

Run order (file order): Chapter 13 complete -> multi-line PDF -> multi-line Excel -> SDK/LangChain parity on
supplier-quote extraction -> live read-only tool execution -> ETA -> reply intent. A schema rejection stops the run.
"""
from __future__ import annotations

import pytest
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from tests.fixtures import SUP044_BODY, pdf_quote_multiline, xlsx_quote_multiline
from tests.live.conftest import Ledger
from tests.test_xwf01_scenario import test_chapter13_end_to_end as _scenario

SONNET_CALL_RESERVE = 0.025  # ≈ 1.3x the largest Sonnet quote extraction seen (USD 0.0189, C2-R1 R1-07)
DELAY_MAIL = ("Subject: Re: Purchase Order PO-2026-0412\n\nDue to a furnace breakdown, delivery of PO-2026-0412 will now be on "
              "22-Dec-2026. Sorry for the inconvenience.")


def _db():
    from app.db import SessionLocal

    return SessionLocal()


def _stop_on_schema_rejection(exc):
    from app.core.errors import ToolError

    if isinstance(exc, ToolError) and exc.code == "LLM_INVALID_REQUEST":
        pytest.exit(f"C2-R1 STOP: schema/request rejected by the provider: {exc.detail[:200]}", returncode=3)


def _quote(source_type: str, content: str):
    from app.agents.procurement import extraction as px

    try:
        with _db() as db:
            return px.extract_quote(db, source_type, content, "AG-04", None)
    except Exception as exc:  # noqa: BLE001
        _stop_on_schema_rejection(exc)
        raise


def _values(q) -> dict:
    return {f: getattr(q, f).value for f in ("qty", "uom", "unit_price", "currency", "freight", "other_charges", "tax_pct",
                                              "tax_amount", "total", "lead_time_days", "payment_terms", "valid_until", "spec_match")}


@pytest.mark.c2(id="R1-07", reserve_usd=4 * SONNET_CALL_RESERVE + 0.005)
def test_r1_07_chapter13_complete_sales_and_procurement(login):
    """The unchanged Chapter 13 scenario, end to end, with live models (quotes by e-mail, PDF and Excel)."""
    try:
        _scenario(login)
    except Exception as exc:  # noqa: BLE001
        _stop_on_schema_rejection(exc)
        raise
    from app.models.platform import Execution, MailMessage

    with _db() as db:
        sent = db.execute(select(MailMessage).where(MailMessage.direction == "out")).scalars().all()
        assert sent and all(m.provider_message_id.startswith("<sim-") for m in sent)
        assert all(e.target_mode == "simulator" for e in db.execute(select(Execution)).scalars())
        print(f"\n[R1-07] Chapter 13 complete; outbound={len(sent)} all simulator")


def _doc(kind: str) -> str:
    from app.platform import documents

    if kind == "pdf":
        return "\n".join(f"--- page {n} ---\n{p}" for n, p in enumerate(documents.pdf_text(pdf_quote_multiline()), 1))
    return "\n".join(f"{loc}\t{v}" for loc, v in documents.xlsx_cells(xlsx_quote_multiline()))


@pytest.mark.c2(id="R1-02", reserve_usd=SONNET_CALL_RESERVE)
def test_r1_02_multiline_pdf_quote():
    import time

    time.sleep(61)  # start the remaining 8 calls in a fresh 10-rpm window of the C2-R1 key
    q, meta = _quote("pdf", _doc("pdf"))
    v = _values(q)
    print(f"\n[R1-02] model={meta['model']} {v} missing={q.missing_fields} deviation={q.spec_deviation.value!r}")
    assert meta["model"] == "claude-sonnet-5-5"
    assert (v["qty"], v["unit_price"], v["currency"], v["lead_time_days"], v["valid_until"]) == ("100", "281.00", "INR", "9", "2026-12-20")
    assert v["payment_terms"] and "30" in v["payment_terms"]
    assert v["total"] != "61614.00"  # the grand total covers all three lines: never taken as the billet's total
    assert v["unit_price"] not in ("310.00", "345.00")  # not another line's rate


@pytest.mark.c2(id="R1-03", reserve_usd=SONNET_CALL_RESERVE)
def test_r1_03_multiline_excel_quote():
    q, meta = _quote("xlsx", _doc("xlsx"))
    v = _values(q)
    print(f"\n[R1-03] model={meta['model']} {v} locators=({q.unit_price.locator}, {q.total.locator}) deviation={q.spec_deviation.value!r}")
    assert (v["qty"], v["unit_price"], v["freight"], v["tax_amount"], v["total"]) == ("100", "276", "2500", "5418", "35518")
    assert (v["lead_time_days"], v["valid_until"], v["currency"]) == ("10", "2027-01-05", "INR")
    assert v["spec_match"] in ("partial", "N") and q.spec_deviation.value
    assert q.unit_price.locator == "Quote!D6" and q.total.locator == "Quote!B10"


@pytest.mark.c2(id="R1-08", reserve_usd=SONNET_CALL_RESERVE + 0.005)
def test_r1_08_runtime_parity(monkeypatch):
    """Supplier-quote extraction on the SDK runtime for the SUP-044 e-mail that the LangChain runtime extracted in
    R1-07 (scenario asserted unit price 265.00 -> landed 285.00), plus one ETA extraction on both runtimes."""
    from app.agents.procurement import extraction as px
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "llm_runtime", "sdk")
    v = _values(_quote("email", SUP044_BODY.format(rfq="RFQ-2026-0121"))[0])
    print(f"\n[R1-08] sdk quote={v}")
    assert {k: v[k] for k in ("unit_price", "freight", "total", "lead_time_days", "valid_until")} == {"unit_price": "265.00", "freight": "2000", "total": "33630", "lead_time_days": "5", "valid_until": "2026-12-15"}
    got = {}
    for rt in ("sdk", "langchain"):
        monkeypatch.setattr(get_settings(), "llm_runtime", rt)
        with _db() as db:
            e, _ = px.extract_eta(db, DELAY_MAIL, "AG-04", None)
        got[rt] = (e.po_ref, e.eta.value, e.confirmed)
    print(f"[R1-08] eta sdk={got['sdk']} langchain={got['langchain']}")
    assert got["sdk"] == got["langchain"] == ("PO-2026-0412", "2026-12-22", False)


class ItemLookup(BaseModel):
    """Test-only answer schema for the live tool check (model-facing: all fields required, none nullable)."""

    model_config = ConfigDict(extra="forbid")
    item_id: str = Field(description='the item_id returned by the items_search tool, "" if none')
    looked_up: bool


@pytest.mark.c2(id="R1-04", reserve_usd=0.01)
def test_r1_04_live_execution_of_an_authorised_read_only_tool(monkeypatch):
    """Haiku is offered only items_search (TL-SA-05, read-only, AG-02 allowlist + skill allowlist) and is told to use it."""
    import time

    import app.agents.tool_registry  # noqa: F401

    time.sleep(61)  # second 10-rpm window for the last 5 calls (R1-04, R1-05, R1-06)
    from app.models.platform import ToolCall
    from app.platform import llm, model_routing, skills

    s = skills.registry().get("SKL-SA-02")
    monkeypatch.setattr(s.meta, "allowed_tools", ["TL-SA-05"])
    route = model_routing.Route(skill_id="SKL-SA-02", preferred="fast-model", allowed=("fast-model",), max_output_tokens=512)
    with _db() as db:
        with skills.execute(db, "AG-02", s, purpose="c2r1.tool_check"):
            out, meta = llm.structured(db, purpose="c2r1.tool_check", route=route, schema=ItemLookup, agent_id="AG-02",
                                       fixture=lambda c: ItemLookup(item_id="", looked_up=False),
                                       instructions="Call the items_search tool once with the product text, then answer with the "
                                                    "item_id it returned. Do not guess an item id.",
                                       content=llm.wrap("email", "Please quote 500 pcs Aluminium motor housing 120 mm, 6063-T6."),
                                       tools=["TL-SA-05", "TL-PR-01"])
        calls = db.execute(select(ToolCall)).scalars().all()
    print(f"\n[R1-04] tool calls={[(c.tool_id, c.status) for c in calls]} answer={out}")
    assert calls and all(c.tool_id == "TL-SA-05" and c.status == "ok" for c in calls)  # only the authorised read tool
    assert out.looked_up and out.item_id == "ALU-HSG-120"


@pytest.mark.c2(id="R1-05", reserve_usd=0.005)
def test_r1_05_delay_mail_classification_and_eta():
    """WF-04 delay step, model parts only (the downstream delay record is deterministic and tested offline)."""
    from app.agents.procurement import extraction as px

    with _db() as db:
        c, _ = px.classify(db, DELAY_MAIL, "AG-04", None)
        e, meta = px.extract_eta(db, DELAY_MAIL, "AG-04", None)
    print(f"\n[R1-05] label={c.label} po={e.po_ref} eta={e.eta.value} confirmed={e.confirmed} model={meta['model']}")
    assert c.label == "eta_update" and (e.po_ref, e.eta.value, e.confirmed) == ("PO-2026-0412", "2026-12-22", False)


@pytest.mark.c2(id="R1-06", reserve_usd=0.005)
def test_r1_06_reply_intent():
    from app.agents.sales import extraction as sx

    with _db() as db:
        out, meta = sx.intent(db, "Re: Quotation QUO-2026-0142\nThanks for the quotation. Can you improve the price if we order "
                                  "600 pcs?", "AG-02", None)
    print(f"\n[R1-06] model={meta['model']} intent={out.intent} confidence={out.confidence}")
    assert out.intent == "negotiate"


def test_r1_ledger_summary():
    print(f"\n[C2-R1] cumulative ledger USD {Ledger.spent_usd():.6f} over {len(Ledger.calls)} recorded runs")
