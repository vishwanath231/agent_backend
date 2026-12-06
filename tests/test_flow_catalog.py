"""Agent Flow (PROPOSED, read-only visualisation): the relationships the catalog reads from code, its labels, RBAC,
data protection, and the execution view of a Chapter 13 run."""
from __future__ import annotations

import inspect
import sys

import pytest

from tests.test_xwf01_scenario import SE, SH, send_mail
from tests.fixtures import ENQUIRY_BODY, ENQUIRY_SUBJECT

OP = "operator@company.example"
FORBIDDEN_KEYS = {"input", "result", "state", "package", "amount", "decisions", "data", "prompt", "system_prompt",
                  "sections", "body", "password_hash", "api_key", "secret", "summary_text"}


@pytest.fixture(scope="module")
def cat():
    from app.main import load_agents
    from app.platform import flow_catalog

    load_agents()
    return flow_catalog.static_catalog()


def _wf(cat, wid):
    return next(w for w in cat["workflows"] if w["id"] == wid)


def _step(cat, wid, name):
    return next(s for s in _wf(cat, wid)["steps"] if s["name"] == name)


def _cap(cat, name):
    return next(c for c in cat["capabilities"] if c["name"] == name)


def _branches(step):
    return {(b["kind"], b.get("target")) for b in step["branches"]}


def _keys(obj, path=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k, f"{path}.{k}"
            yield from _keys(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _keys(v, f"{path}[{i}]")


# ------------------------------------------------------------------ relationships read from code
def test_registries_are_complete(cat):
    from app.platform.runtime import CAPABILITIES
    from app.platform.tools import TOOLS
    from app.platform.workflow import DEFINITIONS

    assert {c["name"] for c in cat["capabilities"]} == set(CAPABILITIES)
    assert {t["id"] for t in cat["tools"]} == set(TOOLS)
    assert {w["id"] for w in cat["workflows"]} == set(DEFINITIONS)
    for w in cat["workflows"]:
        assert {s["name"] for s in w["steps"]} == set(DEFINITIONS[w["id"]].steps)


def test_agents_assistants_and_restricted_interfaces(cat):
    kinds = {a["id"]: (a["kind"], a["stub"]) for a in cat["agents"]}
    assert kinds["AG-02"] == ("assistant", False) and kinds["AG-04"] == ("assistant", False)
    for aid in ("AG-03", "AG-05", "AG-08"):
        assert kinds[aid] == ("restricted_interface", True)  # never shown as an autonomous agent
    assert set(kinds) == {"AG-02", "AG-03", "AG-04", "AG-05", "AG-08"}
    related = {a["id"]: set(a["related_agents"]) for a in cat["agents"]}
    assert related["AG-02"] == {"AG-03", "AG-04", "AG-05", "AG-08"}  # WF-01 queues their capabilities
    assert "AG-03" in related["AG-04"]  # shortage.identified from the inventory interface
    # the inverse direction: who requests an interface's capabilities, who consumes its events
    assert related["AG-03"] == {"AG-02", "AG-04"}  # WF-01 requests it; AG-04 consumes its shortage event
    assert related["AG-05"] == {"AG-02"} and related["AG-08"] == {"AG-02"}
    assert "AG-02" in related["AG-04"]  # WF-01 asks AG-04 for supply options


def test_every_reference_exists(cat):
    caps = {c["name"] for c in cat["capabilities"]}
    tools = {t["id"] for t in cat["tools"]}
    skills = {s["id"] for s in cat["skills"]}
    for c in cat["capabilities"]:
        assert set(c["enqueues"]) <= caps, c["name"]
        assert {s["id"] for s in c["skills"]} <= skills, c["name"]
        assert {t["id"] for t in c["tools"]} <= tools, c["name"]
    for w in cat["workflows"]:
        names = {s["name"] for s in w["steps"]}
        for s in w["steps"]:
            assert set(s["capabilities"]) <= caps
            for b in s["branches"]:
                assert b.get("target") is None or b["target"] in names, (w["id"], s["name"], b)
                assert b["label"], (w["id"], s["name"], b)
    for s in cat["skills"]:
        assert set(s["allowed_tools"]) <= tools and set(s["capabilities"] or []) <= caps


def test_wf01_branches(cat):
    supply = _step(cat, "WF-01", "supply")
    assert supply["kind"] == "decision"
    assert _branches(supply) == {("tasks", "supply_options"), ("goto", "leadtime")}
    labels = {b["target"]: b["label"] for b in supply["branches"]}
    assert labels["supply_options"].startswith("Stock short") and labels["leadtime"].startswith("Stock available")
    assert "INV.SHORTAGE_CALC" in supply["capabilities"]

    wait = _step(cat, "WF-01", "await_approval")
    assert wait["kind"] == "approval"
    assert {("approved", "after_approval"), ("rejected", "revise_wait"), ("human", "policy")} <= _branches(wait)
    assert set(wait["approvals"]) == {"AP-QUO-SEND", "AP-DISC", "AP-DEL-COMMIT"}
    revise = next(b for b in wait["branches"] if b["kind"] == "human")
    assert revise["key"] == "quotation.revised"
    assert {r["ref"] for r in revise["resumed_by"]} >= {"PATCH /api/v1/sales/quotations/{qid}",
                                                         "POST /api/v1/sales/customers/{cid}/credit-override"}
    closed = next(b for b in _step(cat, "WF-01", "after_send")["branches"] if b["kind"] == "event")
    assert closed["key"] == "opportunity.closed"
    assert [r["ref"] for r in closed["resumed_by"]] == ["POST /api/v1/sales/opportunities/{oid}/stage"]


def test_wf02_branches_and_resume_sources(cat):
    assert _branches(_step(cat, "WF-02", "rfq_approval")) == {("approved", "rfq_send"), ("rejected", "rfq_confirm")}
    assert _branches(_step(cat, "WF-02", "selection_approval")) == {("approved", "po_draft"), ("rejected", "selection")}
    assert {("approved", "po_send"), ("rejected", "po_revise")} <= _branches(_step(cat, "WF-02", "po_approval"))
    collect = _step(cat, "WF-02", "collect")
    quotes = next(b for b in collect["branches"] if b["kind"] == "event")
    assert quotes["key"] == "rfq.quotes_complete" and quotes["target"] == "compare"
    assert {r["ref"] for r in quotes["resumed_by"]} == {"PRC.EXTRACT_QUOTE", "POST /api/v1/procurement/rfqs/{rid}/close-collection",
                                                        "JOB-03"}
    # Known gap, shown as such: nothing in the code signals po.revised (the UI says "none found in code").
    revise = next(b for b in _step(cat, "WF-02", "po_revise")["branches"] if b["kind"] == "human")
    assert revise["key"] == "po.revised" and revise["resumed_by"] == []
    assert [s["ref"] for s in _wf(cat, "WF-02")["started_by"]][0] == "PRC.HANDLE_PR"


def test_events_and_subscriptions(cat):
    shortage = next(e for e in cat["events"] if e["type"] == "shortage.identified")
    assert [(p["ref"], p["agent"]) for p in shortage["producers"]] == [("INV.SHORTAGE_CALC", "AG-03")]
    assert [s["enqueues"] for s in shortage["subscribers"]] == [["PRC.HANDLE_PR"]]
    assert {e["type"] for e in _cap(cat, "INV.SHORTAGE_CALC")["events"]} == {"shortage.identified"}
    assert "WF-02" in _cap(cat, "PRC.HANDLE_PR")["workflow_starts"]
    assert "WF-01" in _cap(cat, "SALES.MONITOR_MAIL")["workflow_starts"]
    assert "WF-04" in _cap(cat, "PRC.TRACK_CONFIRM")["workflow_starts"]
    # supplier delay: a notification to the sales owner and Sales Head, never a cross-agent call
    dm = _cap(cat, "PRC.DELAY_MANAGE")
    assert {"kind": "supply_delay", "audience": ["record owner", "sales_head"]} in dm["notifications"]
    assert dm["enqueues"] == []


def test_no_false_enqueues(cat):
    """Only runtime.enqueue counts; a capability name used as a filter or label is not a call."""
    assert set(_cap(cat, "PRC.MONITOR_MAIL")["enqueues"]) == {"PRC.EXTRACT_QUOTE", "PRC.TRACK_CONFIRM"}
    for name in ("PRC.SEND_SUPPLIER_FOLLOWUP", "SALES.SEND_FOLLOWUP", "SALES.EXTRACT_ENQUIRY", "SALES.SEND_QUOTATION"):
        assert _cap(cat, name)["enqueues"] == [], name
    # the console re-run is its only trigger outside WF-01 (listing enquiries by capability is not a trigger)
    assert [t["ref"] for t in _cap(cat, "SALES.EXTRACT_ENQUIRY")["triggers"]] == ["POST /api/v1/sales/enquiries/{eid}/reextract"]


def test_tools_classification(cat):
    t = {x["id"]: x for x in cat["tools"]}
    assert t["TL-PL-04"]["execution_service_only"] and t["TL-PL-04"]["approval_controlled"] and t["TL-PL-04"]["external"]
    assert t["TL-PL-04"]["classification"] == "action"
    assert t["TL-SA-11"]["classification"] == "validation"
    assert t["TL-PR-11"]["used_by"] == ["PRC.COMPARE"] and t["TL-PR-11"]["skills"] == ["SKL-PR-07"]
    assert all(x["effect"] == "read" for x in t.values() if x["model_callable"])


def test_labels_are_complete_and_current(cat):
    from app.platform import flow_labels as L
    from app.platform.runtime import CAPABILITIES
    from app.platform.tools import TOOLS
    from app.platform.workflow import DEFINITIONS

    assert set(L.CAPABILITIES) == set(CAPABILITIES)
    assert set(L.TOOLS) == set(TOOLS)
    assert set(L.WORKFLOWS) == set(DEFINITIONS)
    for wid, d in DEFINITIONS.items():
        assert set(L.STEPS[wid]) == set(d.steps), wid
    keys = {f"{w['id']}:{s['name']}:{b['kind']}:{b.get('target') or ''}" for w in cat["workflows"] for s in w["steps"]
            for b in s["branches"]}
    assert set(L.BRANCHES) <= keys, set(L.BRANCHES) - keys  # no stale branch wording
    assert {e["type"] for e in cat["events"]} <= set(L.EVENTS)
    assert {a["action"] for a in cat["approvals"]} == set(L.APPROVALS)
    for cap, outcomes in L.CAPABILITY_OUTCOMES.items():
        src = inspect.getsource(sys.modules[inspect.unwrap(CAPABILITIES[cap].handler).__module__])
        for o in outcomes:
            assert o["evidence"] in src, (cap, o["evidence"])


def test_cross_agent_handoffs_are_real(cat):
    """XWF-01 is assembled only from implemented couplings: queued peer tasks, outbox events and notifications."""
    wf01 = _wf(cat, "WF-01")
    peers = {c for s in wf01["steps"] for c in s["capabilities"] if not c.startswith("SALES.")}
    assert peers == {"INV.CHECK_AVAILABILITY", "INV.SHORTAGE_CALC", "PRC.SUPPLY_OPTIONS", "PRD.LEADTIME_ESTIMATE", "FIN.PRICE_QUOTE"}
    ev = {e["type"]: e for e in cat["events"]}
    assert [s["signals"] for s in ev["order.confirmed"]["subscribers"]] == [["demand.confirmed"]]
    assert [s["enqueues"] for s in ev["mail.received"]["subscribers"]] == [["PRC.MONITOR_MAIL", "SALES.MONITOR_MAIL"]]
    assert "order.confirmed" in {s["ref"] for s in cat["signals"]["demand.confirmed"]}
    assert "grn.posted" in {s["ref"] for s in cat["signals"]["po.closed"]}


# ------------------------------------------------------------------ API: RBAC and data protection
def test_flow_api_requires_agents_read(login):
    se = login(SE)
    assert se.get("/api/v1/flow/catalog").status_code == 403
    assert se.get("/api/v1/flow/execution?workflow_id=WF-X").status_code == 403


def test_flow_catalog_api(login):
    r = login(OP).get("/api/v1/flow/catalog")
    assert r.status_code == 200, r.text
    body = r.json()
    assert {"agents", "capabilities", "skills", "tools", "workflows", "events", "approvals", "environment", "outcomes",
            "cross_agent"} <= set(body)
    assert all(a["roles"] is not None for a in body["approvals"])  # agent_operator holds policies.read
    tl14 = next(t for t in body["tools"] if t["id"] == "TL-PR-14")
    assert tl14["availability"]["status"] == "not_available"
    for s in body["skills"]:
        assert not {"sections", "body", "prompt", "content"} & set(s), s["id"]
    bad = [p for k, p in _keys(body) if k in {"prompt", "system_prompt", "sections", "password_hash", "api_key", "secret"}]
    assert bad == []


def test_flow_catalog_without_policy_hides_roles(app):
    from app.db import SessionLocal
    from app.platform import flow_catalog

    with SessionLocal() as db:
        out = flow_catalog.catalog(db, include_policy=False)
    assert all(a["roles"] is None for a in out["approvals"])


def test_flow_execution_chapter13(login):
    se, sh, op = login(SE), login(SH), login(OP)
    send_mail(se, "sales", "priya.raman@kaverimotion.example", ENQUIRY_SUBJECT, ENQUIRY_BODY)
    wfs = op.get("/api/v1/workflows").json()["items"]
    wf01 = next(w for w in wfs if w["definition"] == "WF-01")

    r = op.get(f"/api/v1/flow/execution?workflow_id={wf01['id']}")
    assert r.status_code == 200, r.text
    ex = r.json()
    assert ex["focus"]["kind"] == "workflow" and ex["workflow"]["id"] == wf01["id"]
    logged = [e["step"] for e in ex["workflow"]["log"]]
    assert logged[:2] == ["extract", "identify"] and "await_approval" in logged
    assert ex["workflow"]["status"] == "waiting" and ex["workflow"]["wait_kind"] == "approval"
    steps = {t["workflow_step"] for t in ex["tasks"]}
    assert {"extract", "identify", "avail", "supply", "draft", "policy"} <= steps
    extract = next(t for t in ex["tasks"] if t["capability"] == "SALES.EXTRACT_ENQUIRY")
    assert extract["status"] in {"completed", "completed_with_gaps"} and extract["started_at"] and extract["finished_at"]
    assert any(s["skill_id"] == "SKL-SA-02" for s in extract["skills"])
    assert extract["llm"] is None or extract["llm"]["calls"] >= 1
    # cross-agent: the shortage started WF-02 in the same trace
    assert any(w["definition"] == "WF-02" for w in ex["related_workflows"])
    assert "shortage.identified" in {e["type"] for e in ex["events"]}
    apr = next(a for a in ex["approvals"] if a["action"] == "AP-QUO-SEND")
    assert apr["status"] == "pending" and apr["band"] == "B2"
    # data protection: no payloads, state, prompts, approval amounts or packages, event data
    bad = [p for k, p in _keys(ex) if k in FORBIDDEN_KEYS]
    assert bad == [], bad

    # focus on one task of the run
    t = op.get(f"/api/v1/flow/execution?task_id={extract['id']}").json()
    assert t["focus"]["kind"] == "task" and t["focus"]["task"]["id"] == extract["id"]
    assert t["workflow"]["id"] == wf01["id"]
    _ = sh  # sales head can read it too (agents.read)
    assert sh.get(f"/api/v1/flow/execution?task_id={extract['id']}").status_code == 200


def test_flow_execution_validation(login):
    op = login(OP)
    assert op.get("/api/v1/flow/execution").status_code == 422
    assert op.get("/api/v1/flow/execution?task_id=a&workflow_id=b").status_code == 422
    assert op.get("/api/v1/flow/execution?task_id=TSK-NOPE").status_code == 404
    assert op.get("/api/v1/flow/execution?workflow_id=WF-NOPE").status_code == 404
