"""C2-D1: supplier-quote extraction schema compatibility (SKL-PR-02 v2). Offline, no model calls.

Claude structured outputs compile the schema with documented limits: at most 24 optional parameters and 16 union-typed
(incl. nullable) parameters. QuoteExtraction (canonical, unchanged) exceeds both; the model receives QuoteExtractionLLM
(0 optional, 0 unions) and code maps it back deterministically."""
from __future__ import annotations

import json

import anthropic
import pytest
from pydantic import ValidationError

from tests.fixtures import SUP044_BODY, pdf_quote_multiline, pdf_quote_sup011, xlsx_quote_multiline, xlsx_quote_sup019

OPTIONAL_LIMIT, UNION_LIMIT = 24, 16


def budget(model) -> tuple[int, int]:
    """(optional, union) parameter counts of the JSON schema the model receives, with $ref expanded per use."""
    s = anthropic.transform_schema(model)
    defs = s.get("$defs", {})
    opt = uni = 0

    def walk(n):
        nonlocal opt, uni
        if isinstance(n, dict):
            if "$ref" in n:
                walk(defs[n["$ref"].split("/")[-1]])
                return
            if n.get("type") == "object":
                req = set(n.get("required", []))
                for k, v in n.get("properties", {}).items():
                    opt += k not in req
                    uni += "anyOf" in v or isinstance(v.get("type"), list)
            for k, v in n.items():
                if k != "$defs":
                    walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)

    walk(s)
    return opt, uni


def test_every_model_facing_skill_schema_is_within_the_provider_limits():
    from app.platform import skills

    seen = {}
    for s in skills.registry().skills.values():
        if s.meta.output_model:
            seen[s.id] = budget(skills.load_model(s.meta.output_model))
    over = {k: v for k, v in seen.items() if v[0] > OPTIONAL_LIMIT or v[1] > UNION_LIMIT}
    assert seen and not over, f"schemas over the structured-output limits (optional<=24, unions<=16): {over}"


def test_quote_schema_v2_has_no_optional_and_no_nullable_parameters():
    from app.agents.procurement.extraction import QuoteExtraction, QuoteExtractionLLM

    assert budget(QuoteExtractionLLM) == (0, 0)
    assert budget(QuoteExtraction) == (45, 28)  # canonical model: kept for business code, never sent to the model


def _documents():
    from app.platform import documents

    docs = [("email", SUP044_BODY.format(rfq="RFQ-2026-0121"))]
    for data in (pdf_quote_sup011(), pdf_quote_multiline()):
        docs.append(("pdf", "\n".join(f"--- page {n} ---\n{p}" for n, p in enumerate(documents.pdf_text(data), 1))))
    for data in (xlsx_quote_sup019(), xlsx_quote_multiline()):
        docs.append(("xlsx", "\n".join(f"{loc}\t{v}" for loc, v in documents.xlsx_cells(data))))
    with open("skills/supplier-quote-extraction/examples/eval.jsonl", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                i = json.loads(line)["input"]
                docs.append((i["source_type"], i["content"]))
    return docs


def _canonical_cases():
    from app.agents.procurement.extraction import fixture_extract_quote

    return [(st, c, fixture_extract_quote(st, c)) for st, c in _documents()]


def test_mapping_is_lossless_for_every_fixture_and_eval_document():
    from app.agents.procurement.extraction import QuoteExtractionLLM

    cases = _canonical_cases()
    assert len(cases) >= 10
    for st, _content, q in cases:
        expected = q.model_copy(deep=True)
        for f in type(expected).model_fields:  # canonical normal form: no locator without a value
            fv = getattr(expected, f)
            if hasattr(fv, "locator") and fv.value is None:
                fv.locator = None
        assert QuoteExtractionLLM.from_canonical(q).to_canonical() == expected, st


def test_multiline_pdf_and_excel_fixtures_parse_with_locators():
    docs = _documents()
    pdf, xlsx = docs[2][1], docs[4][1]  # the multi-line PDF and Excel documents
    assert "--- page 1 ---" in pdf and "Aluminium billet 6063-T6 - 100 kg @ 281.00" in pdf and "Valid till 20-Dec-2026" in pdf
    assert "Quote!A6\tAluminium billet 6063-T6" in xlsx and "Quote!D6\t276" in xlsx and "Quote!B10\t35518" in xlsx
    assert docs


def test_empty_string_means_not_stated_and_values_are_never_changed():
    from app.agents.procurement.extraction import QUOTE_FIELDS, QuoteExtractionLLM

    raw = {f: {"value": "", "locator": ""} for f in QUOTE_FIELDS}
    raw.update(unit_price={"value": " 281.00 ", "locator": "page 1 line 5"}, total={"value": "", "locator": "page 1 line 9"},
               currency={"value": "INR", "locator": "page 1 line 3"})
    out = QuoteExtractionLLM.model_validate({**raw, "missing_fields": ["total"], "suspected_instructions": [],
                                             "confidence": 0.8}).to_canonical()
    assert (out.unit_price.value, out.unit_price.locator) == ("281.00", "page 1 line 5")
    assert (out.total.value, out.total.locator) == (None, None)  # a locator without a value is dropped
    assert out.freight.value is None and out.currency.value == "INR" and out.missing_fields == ["total"]


@pytest.mark.parametrize("mutate", [
    lambda d: d["qty"].update(value=None),   # null is not allowed
    lambda d: d.pop("freight"),               # every field is required
    lambda d: d["qty"].update(extra="x"),     # no extra keys
    lambda d: d.update(confidence=1.5),       # range
])
def test_model_facing_schema_is_strict(mutate):
    from app.agents.procurement.extraction import QUOTE_FIELDS, QuoteExtractionLLM

    d = {f: {"value": "", "locator": ""} for f in QUOTE_FIELDS} | {"missing_fields": [], "suspected_instructions": [], "confidence": 0.5}
    mutate(d)
    with pytest.raises(ValidationError):
        QuoteExtractionLLM.model_validate(d)


def test_skill_contract_v2_is_pinned_and_callers_get_the_canonical_model(fresh_db):
    from app.agents.procurement import extraction as px
    from app.core.errors import ToolError
    from app.db import SessionLocal
    from app.platform import skills

    s = skills.registry().get("SKL-PR-02")
    assert s.meta.version == "2.0.0" and s.meta.output_model.endswith(":QuoteExtractionLLM")
    with SessionLocal() as db:
        with pytest.raises(ToolError) as ei:
            skills.select(db, "AG-04", purpose="procurement.extract_quote", major=1)
        assert ei.value.code == "SKILL_VERSION_INCOMPATIBLE"
        for st, content, expected in _canonical_cases()[:5]:
            ex, meta = px.extract_quote(db, st, content, "AG-04", None)  # mock mode: fixture provider
            assert isinstance(ex, px.QuoteExtraction) and ex.unit_price.value == expected.unit_price.value
            assert "SKL-PR-02@2.0.0" in meta["skills"]
