"""Agent Flow catalog (read-only, PROPOSED-AGENT-FLOW): how agents, capabilities, skills, tools, workflows and events
connect, for the console's Agent Flow screens.

Nothing in this module is a hand-maintained relationship. Everything is read from the running registries or from the
code itself:

* agents and capabilities: ``runtime.CAPABILITIES`` (agent names from ``app.api.platform.AGENTS``);
* tools: ``tools.TOOLS``; skills: ``skills.registry()`` front matter (never prompt text, sections or file content);
* workflows: ``workflow.DEFINITIONS``. Each step's branches are read from its source with ``ast``: the Goto, WaitTasks,
  WaitApproval, WaitEvent, WaitHuman and Finish results it can return, and the capabilities it enqueues;
* event subscriptions: ``events._SUBSCRIBERS``. Event producers, workflow starts, workflow signals, approvals,
  notifications and external sends are read from the source of capability handlers, event subscribers, API endpoints
  and scheduled jobs (following helper functions in ``app.agents``);
* last-execution figures: aggregate counts over tasks, tool calls and skill executions.

Business wording for the simplified view comes from ``flow_labels`` (tested against this catalog). The catalog is
descriptive only: no business execution path imports this module and nothing here changes state.
"""
from __future__ import annotations

import ast
import builtins
import importlib
import inspect
import re
import textwrap
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from types import FunctionType, ModuleType
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

CAP_RE = re.compile(r"^[A-Z]{2,5}\.[A-Z_]+$")
SKL_RE = re.compile(r"^SKL-(SA|PR|PL)-\d{2}$")
TL_RE = re.compile(r"^TL-[A-Z]{2}-\d{2}$")
AP_RE = re.compile(r"^AP-[A-Z]+(-[A-Z]+)*$")
WF_RE = re.compile(r"^X?WF-\d{2}$")
FOLLOW_PREFIX = ("app.agents", "app.api")  # helpers followed when reading a handler (business and API code, not the platform)
MAX_DEPTH = 4

# Simulated peers (app/agents/stubs/peers.py): documented contracts behind restricted interfaces, not autonomous agents.
ASSISTANTS = ("AG-02", "AG-04")
VALIDATION_TOOL_HINTS = ("check", "validate", "guard", "policy.")


# ------------------------------------------------------------------ static reading of the code
@dataclass
class Facts:
    """What a function (and the agent helpers it calls) can do, read from its source."""
    enqueues: set[str] = field(default_factory=set)
    events: set[tuple[str, str]] = field(default_factory=set)  # (event type, producer)
    workflow_starts: set[str] = field(default_factory=set)
    signals: set[str] = field(default_factory=set)  # wait-key prefixes, e.g. "rfq.submitted"
    approvals_requested: set[str] = field(default_factory=set)
    approvals_required: set[str] = field(default_factory=set)  # verified before the action / bound to a send
    skills: set[str] = field(default_factory=set)
    tools: set[str] = field(default_factory=set)
    notifications: set[tuple[str, tuple[str, ...]]] = field(default_factory=set)  # (kind, audience)
    sends: set[str] = field(default_factory=set)  # approval action bound to an execution-service send
    models: set[str] = field(default_factory=set)  # SQLAlchemy model classes read or written
    jumps: set[tuple[str, str, str]] = field(default_factory=set)  # direct step jumps: (to step, wait kind, wait key)

    def merge(self, o: Facts) -> None:
        for k in self.__dataclass_fields__:
            getattr(self, k).update(getattr(o, k))


def _source_tree(fn: Any) -> ast.AST | None:
    try:
        return ast.parse(textwrap.dedent(inspect.getsource(fn)))
    except (OSError, TypeError, SyntaxError):
        return None


def _consts(node: ast.AST | None) -> list[str]:
    """String constants inside an expression (both branches of a conditional, list items ...)."""
    if node is None:
        return []
    return [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def _key_prefix(node: ast.AST | None) -> str | None:
    """'rfq.submitted' from f"rfq.submitted:{rfq.id}" (or a plain constant key)."""
    if isinstance(node, ast.JoinedStr) and node.values and isinstance(node.values[0], ast.Constant):
        return str(node.values[0].value).split(":", 1)[0] or None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.split(":", 1)[0]
    return None


def _call_name(call: ast.Call) -> str:
    f = call.func
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""


def _arg(call: ast.Call, pos: int, kw: str) -> ast.AST | None:
    for k in call.keywords:
        if k.arg == kw:
            return k.value
    return call.args[pos] if len(call.args) > pos else None


def _local_imports(tree: ast.AST) -> dict[str, Any]:
    """Names imported inside the function body (``from app.agents.procurement.service import pr_line``)."""
    out: dict[str, Any] = {}
    for n in ast.walk(tree):
        try:
            if isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
                mod = importlib.import_module(n.module)
                for a in n.names:
                    obj = getattr(mod, a.name, None)
                    if obj is None:
                        try:
                            obj = importlib.import_module(f"{n.module}.{a.name}")
                        except ImportError:
                            continue
                    out[a.asname or a.name] = obj
            elif isinstance(n, ast.Import):
                for a in n.names:
                    out[a.asname or a.name.split(".")[0]] = importlib.import_module(a.name if a.asname else a.name.split(".")[0])
        except ImportError:
            continue
    return out


def _resolve(expr: ast.AST, ns: dict[str, Any]) -> Any:
    if isinstance(expr, ast.Name):
        return ns.get(expr.id, getattr(builtins, expr.id, None))
    if isinstance(expr, ast.Attribute):
        base = _resolve(expr.value, ns)
        return getattr(base, expr.attr, None) if base is not None else None
    return None


def _is_model(obj: Any) -> bool:
    return isinstance(obj, type) and hasattr(obj, "__table__") and hasattr(obj, "__tablename__")


def _literal(node: ast.AST) -> Any:
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return _UNKNOWN


_UNKNOWN = object()


def _enqueue_fn() -> Any:
    from app.platform.runtime import enqueue

    return enqueue


def _value_consts(node: ast.AST | None) -> list[str]:
    """String values an expression can evaluate to: both arms of `a if cond else b` (never the condition itself)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.IfExp):
        return _value_consts(node.body) + _value_consts(node.orelse)
    if isinstance(node, ast.BoolOp):
        return [c for v in node.values for c in _value_consts(v)]
    return []


def _truth(test: ast.AST, bindings: dict[str, Any]) -> bool | None:
    """Value of an ``if`` test when it only compares parameters bound to call-site constants; None when unknown.
    (``set_stage(db, opp, "quoted", AG)`` can never take the ``if stage == "won"`` branch.)"""
    if isinstance(test, ast.BoolOp):
        vals = [_truth(v, bindings) for v in test.values]
        if isinstance(test.op, ast.And):
            return False if False in vals else (True if all(v is True for v in vals) else None)
        return True if True in vals else (False if all(v is False for v in vals) else None)
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        v = _truth(test.operand, bindings)
        return None if v is None else not v
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.left, ast.Name) and test.left.id in bindings:
        left, right = bindings[test.left.id], _literal(test.comparators[0])
        if right is _UNKNOWN:
            return None
        op = test.ops[0]
        if isinstance(op, ast.Eq):
            return left == right
        if isinstance(op, ast.NotEq):
            return left != right
        if isinstance(op, ast.In):
            return left in right
        if isinstance(op, ast.NotIn):
            return left not in right
    return None


def _bindings(call: ast.Call, target: FunctionType, outer: dict[str, Any]) -> dict[str, Any]:
    """Call-site constants (or constants already bound in the caller) by the callee's parameter names."""
    try:
        params = list(inspect.signature(target).parameters)
    except (TypeError, ValueError):
        return {}

    def val(n: ast.AST) -> Any:
        if isinstance(n, ast.Constant) and isinstance(n.value, (str, int, bool)):
            return n.value
        if isinstance(n, ast.Name) and n.id in outer:
            return outer[n.id]
        return _UNKNOWN

    out = {}
    for i, a in enumerate(call.args):
        if i < len(params) and (v := val(a)) is not _UNKNOWN:
            out[params[i]] = v
    for k in call.keywords:
        if k.arg and (v := val(k.value)) is not _UNKNOWN:
            out[k.arg] = v
    return out


def code_facts(fn: Any, *, bindings: dict[str, Any] | None = None, _seen: set | None = None, _depth: int = 0) -> Facts:
    """Read ``fn``'s source (and the agent and API helpers it calls, up to MAX_DEPTH) for the relationships the catalog
    shows. Branches that cannot run for the constants a caller passes are skipped."""
    from app.platform.runtime import CAPABILITIES

    facts = Facts()
    seen = _seen if _seen is not None else set()
    fn = inspect.unwrap(fn)
    bindings = bindings or {}
    key = (id(fn), tuple(sorted((k, repr(v)) for k, v in bindings.items())))
    if key in seen or not isinstance(fn, FunctionType):
        return facts
    seen.add(key)
    tree = _source_tree(fn)
    if tree is None:
        return facts
    ns = {**fn.__globals__, **_local_imports(tree)}
    # closure values (e.g. scheduler.j_report(cap, kind) -> the capability it enqueues)
    closure: dict[str, str] = {}
    for var, cell in zip(fn.__code__.co_freevars, fn.__closure__ or (), strict=False):
        try:
            v = cell.cell_contents
        except ValueError:
            continue
        if isinstance(v, str):
            closure[var] = v
    # simple local assignments (`cap = "SALES.MONITOR_MAIL" if ... else "PRC.MONITOR_MAIL"`)
    local: dict[str, list[str]] = defaultdict(list)
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            local[n.targets[0].id] += _value_consts(n.value)

    def values(node: ast.AST | None) -> list[str]:
        """What an argument can be: literals, call-site bindings, local assignments, closure cells, module constants."""
        if isinstance(node, ast.Name):
            if node.id in bindings:
                return [bindings[node.id]] if isinstance(bindings[node.id], str) else []
            if node.id in local:
                return local[node.id]
            if node.id in closure:
                return [closure[node.id]]
            return [ns[node.id]] if isinstance(ns.get(node.id), str) else []
        return _value_consts(node)

    def on_call(node: ast.Call, guards: list[ast.AST]) -> None:
        name = _call_name(node)
        target = _resolve(node.func, ns)
        if target is _enqueue_fn():  # the only way a capability is invoked (runtime.enqueue)
            facts.enqueues.update(c for c in values(_arg(node, 1, "capability_name")) if c in CAPABILITIES)
        if name == "publish":
            types_ = [c for c in values(_arg(node, 1, "event_type")) if "." in c]
            prod = _arg(node, 2, "producer")
            producer = prod.value if isinstance(prod, ast.Constant) else _resolve(prod, ns) if prod is not None else None
            for t in types_:
                facts.events.add((t, producer if isinstance(producer, str) else "?"))
        elif name == "start" and isinstance(node.func, ast.Attribute) \
                and getattr(_resolve(node.func.value, ns), "__name__", "") == "app.platform.workflow":
            facts.workflow_starts.update(c for c in values(_arg(node, 1, "definition")) if WF_RE.match(c))
        elif name == "signal":
            p = _key_prefix(_arg(node, 1, "key"))
            # a generic key (wf.wait_key) guarded by `if wf.wait_key == f"quotation.revised:{...}"`
            for g in ([] if p else reversed(guards)):
                p = next((q for n in ast.walk(g) if isinstance(n, ast.JoinedStr) and (q := _key_prefix(n))), None)
                if p:
                    break
            if p:
                facts.signals.add(p)
        elif name == "notify":
            kind = next(iter(values(_arg(node, 99, "kind"))), None)
            audience = list(values(_arg(node, 99, "role")))
            if _arg(node, 99, "user_id") is not None:
                audience.insert(0, "record owner")
            if kind:
                facts.notifications.add((kind, tuple(dict.fromkeys(audience))))
        elif name == "execute_send":
            for c in values(_arg(node, 99, "approval_action")):
                if AP_RE.match(c):
                    facts.sends.add(c)
                    facts.approvals_required.add(c)
        elif name == "verify_for_execution":
            facts.approvals_required.update(c for c in values(_arg(node, 2, "action")) if AP_RE.match(c))
        elif name == "create" and isinstance(_arg(node, 99, "action"), ast.Name):
            # module constant (followups.ACTION) or a local choice (action = needs[0] if needs else "AP-QUO-SEND")
            facts.approvals_requested.update(c for c in values(_arg(node, 99, "action")) if AP_RE.match(c))
        if _depth < MAX_DEPTH:  # follow agent and API helpers, never the platform
            if isinstance(target, FunctionType) and getattr(target, "__module__", "").startswith(FOLLOW_PREFIX) \
                    and target is not fn:
                facts.merge(code_facts(target, bindings=_bindings(node, target, bindings), _seen=seen, _depth=_depth + 1))

    def on_assign(node: ast.Assign, guards: list[ast.AST]) -> None:
        """`wf.current_step, wf.status = "policy", "running"` under `if wf.wait_kind == "approval"`: a console action
        that moves a waiting workflow to another step directly (then calls workflow.advance)."""
        pairs: list[tuple[ast.AST, ast.AST]] = []
        for t in node.targets:
            if isinstance(t, ast.Tuple) and isinstance(node.value, ast.Tuple):
                pairs += list(zip(t.elts, node.value.elts, strict=False))
            else:
                pairs.append((t, node.value))
        for t, v in pairs:
            if isinstance(t, ast.Attribute) and t.attr == "current_step" and isinstance(v, ast.Constant) and isinstance(v.value, str):
                kind = key = ""
                for g in guards:
                    for n in ast.walk(g):
                        if isinstance(n, ast.Compare) and isinstance(n.left, ast.Attribute) and n.left.attr == "wait_kind":
                            kind = next(iter(_consts(n.comparators[0])), kind)
                        elif isinstance(n, ast.JoinedStr) and (q := _key_prefix(n)):
                            key = q
                facts.jumps.add((v.value, kind, key))

    def visit(node: ast.AST, guards: list[ast.AST]) -> None:
        if isinstance(node, (ast.If, ast.IfExp)):
            t = _truth(node.test, bindings)
            visit(node.test, guards)
            if t is not False:
                for n in (node.body if isinstance(node.body, list) else [node.body]):
                    visit(n, [*guards, node.test])
            if t is not True:
                for n in (node.orelse if isinstance(node.orelse, list) else [node.orelse]):
                    visit(n, guards)
            return
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            v = node.value
            if SKL_RE.match(v):
                facts.skills.add(v)
            elif TL_RE.match(v):
                facts.tools.add(v)
            elif AP_RE.match(v):
                facts.approvals_requested.add(v)
        elif isinstance(node, ast.Name) and _is_model(ns.get(node.id)):
            facts.models.add(ns[node.id].__name__)
        elif isinstance(node, ast.Call):
            on_call(node, guards)
        elif isinstance(node, ast.Assign):
            on_assign(node, guards)
        for child in ast.iter_child_nodes(node):
            visit(child, guards)

    visit(tree, [])
    # approvals that are only verified / send-gated are "required", not "requested"
    facts.approvals_requested -= facts.approvals_required - _created_in(tree)
    return facts


def _created_in(tree: ast.AST) -> set[str]:
    """Approval actions this very function creates or packages (approvals.create(action=...), {'action': 'AP-...'})."""
    out: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and _call_name(n) == "create":
            out.update(c for c in _consts(_arg(n, 99, "action")) if AP_RE.match(c))
        elif isinstance(n, ast.Dict):
            for k, v in zip(n.keys, n.values, strict=False):
                if isinstance(k, ast.Constant) and k.value == "action":
                    out.update(c for c in _consts(v) if AP_RE.match(c))
    return out


# ------------------------------------------------------------------ workflow definitions
def _step_branches(fn: Any) -> tuple[list[dict], set[str]]:
    """Every result a step function can return, in source order, and the capabilities it enqueues."""
    from app.platform.runtime import CAPABILITIES

    tree = _source_tree(fn)
    if tree is None:
        return [], set()
    out: list[dict] = []
    caps: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in CAPABILITIES:
            caps.add(node.value)
        if not isinstance(node, ast.Call):
            continue
        name = _call_name(node)
        def one(pos: int, kw: str, node: ast.Call = node) -> str | None:
            return next(iter(_consts(_arg(node, pos, kw))), None)

        if name == "Goto":
            out.append({"kind": "goto", "target": one(0, "step")})
        elif name == "WaitTasks":
            out.append({"kind": "tasks", "target": one(1, "next"), "timeout": _arg(node, 2, "timeout_s") is not None})
        elif name == "WaitApproval":
            out.append({"kind": "approved", "target": one(1, "on_approved")})
            out.append({"kind": "rejected", "target": one(2, "on_rejected")})
        elif name == "WaitEvent":
            out.append({"kind": "event", "target": one(1, "next"), "key": _key_prefix(_arg(node, 0, "key")),
                        "timeout": _arg(node, 2, "timeout_s") is not None})
        elif name == "WaitHuman":
            out.append({"kind": "human", "target": one(1, "next"), "key": _key_prefix(_arg(node, 0, "key"))})
        elif name == "Finish":
            st = _arg(node, 0, "status")
            out.append({"kind": "finish", "target": None, "status": st.value if isinstance(st, ast.Constant) else "completed"})
    # source order (ast.walk is breadth-first)
    seen: set[tuple] = set()
    uniq = []
    for b in out:
        k = (b["kind"], b.get("target"), b.get("key"), b.get("status"))
        if k not in seen:
            seen.add(k)
            uniq.append(b)
    return uniq, caps


def _step_kind(branches: list[dict]) -> str:
    """approval | end | decision (more than one possible next step) | human | event | tasks | action."""
    kinds = {b["kind"] for b in branches}
    if "approved" in kinds:
        return "approval"
    if kinds == {"finish"}:
        return "end"
    if len({b.get("target") or f"finish:{b.get('status')}" for b in branches}) > 1:
        return "decision"
    for k in ("human", "event", "tasks"):
        if k in kinds:
            return k
    return "action"


# ------------------------------------------------------------------ registries
def _load() -> None:
    from app.main import load_agents

    load_agents()


def _agent_names() -> dict[str, str]:
    from app.api.platform import AGENTS

    return dict(AGENTS)


def _api_endpoints() -> list[dict]:
    """Every API route with the facts of its endpoint function (human actions in the console)."""
    import pkgutil

    import app.api as api_pkg
    from fastapi.routing import APIRoute

    out = []
    for m in pkgutil.iter_modules(api_pkg.__path__):
        mod = importlib.import_module(f"app.api.{m.name}")
        for attr in ("router", "callback_router"):
            r = getattr(mod, attr, None)
            for route in getattr(r, "routes", []):
                if isinstance(route, APIRoute):
                    out.append({"method": sorted(route.methods - {"HEAD"})[0] if route.methods else "GET", "path": route.path,
                                "name": route.endpoint.__name__, "facts": code_facts(route.endpoint)})
    return out


def _jobs() -> list[dict]:
    from app.platform import scheduler

    return [{"id": j.id, "name": j.name, "every_s": j.every_s, "at_ist": list(j.at_ist) if j.at_ist else None,
             "facts": code_facts(j.fn)} for j in scheduler.JOBS]


def _subscribers() -> list[dict]:
    from app.platform import events

    return [{"event_type": et, "name": fn.__name__, "doc": (inspect.getdoc(fn) or "").split("\n")[0], "facts": code_facts(fn)}
            for et, fns in events._SUBSCRIBERS.items() for fn in fns]


def _source(kind: str, ref: str, label: str, agent: str | None = None) -> dict:
    return {"kind": kind, "ref": ref, "label": label, "agent": agent}


def _schema_of(model_name: str) -> str | None:
    import app.models  # noqa: F401
    from app.db import Base

    for mapper in Base.registry.mappers:
        if mapper.class_.__name__ == model_name:
            return mapper.local_table.schema
    return None


def _tool_signature(fn: Any) -> list[dict]:
    out = []
    for p in list(inspect.signature(fn).parameters.values())[1:]:  # first parameter is the session
        if p.kind in (p.VAR_KEYWORD, p.VAR_POSITIONAL):
            continue
        ann = p.annotation if isinstance(p.annotation, str) else getattr(p.annotation, "__name__", str(p.annotation))
        out.append({"name": p.name, "type": "" if ann is inspect.Parameter.empty else str(ann).replace("inspect._empty", ""),
                    "required": p.default is inspect.Parameter.empty})
    return out


def _tool_outputs(fn: Any) -> list[str]:
    tree = _source_tree(fn)
    keys: list[str] = []
    for n in ast.walk(tree) if tree else []:
        if isinstance(n, ast.Return) and isinstance(n.value, ast.Dict):
            keys.extend(k.value for k in n.value.keys if isinstance(k, ast.Constant) and isinstance(k.value, str))
    return list(dict.fromkeys(keys))


def _output_fields(output_model: str | None) -> list[str]:
    if not output_model or ":" not in output_model:
        return []
    mod, cls = output_model.split(":", 1)
    try:
        model = getattr(importlib.import_module(mod), cls)
        return list(getattr(model, "model_fields", {}).keys())
    except (ImportError, AttributeError):
        return []


def _platform_publishers() -> list[tuple[ModuleType, str]]:
    """Platform modules that publish domain events themselves (mail intake, approvals, task runtime, engine, sends)."""
    from app.platform import approvals, execution, mail, runtime, workflow

    return [(mail, "Mail intake (mailbox or simulator)"), (approvals, "Approval engine"), (runtime, "Task runtime"),
            (workflow, "Workflow engine"), (execution, "Execution service")]


def _module_functions(mod: ModuleType) -> list[FunctionType]:
    return [f for _, f in inspect.getmembers(mod, inspect.isfunction) if f.__module__ == mod.__name__]


def _step_approvals(wf: dict, step: str, caps: dict[str, dict], api_facts: dict[str, Facts]) -> list[str]:
    """Approval actions an approval step waits on, read from the code that opens the approval: the capabilities of the
    steps leading to it, or the console actions that resume those steps (walking back up to three steps)."""
    by_name = {s["name"]: s for s in wf["steps"]}
    preds: dict[str, set[str]] = defaultdict(set)
    for s in wf["steps"]:
        for b in s["branches"]:
            if b.get("target"):
                preds[b["target"]].add(s["name"])
    frontier, seen = {step}, {step}
    for _ in range(3):
        nxt: set[str] = set()
        found: set[str] = set()
        for name in frontier:
            for p in preds.get(name, ()):
                if p in seen:
                    continue
                seen.add(p)
                nxt.add(p)
                ps = by_name[p]
                for c in ps["capabilities"]:
                    found.update(caps[c]["approvals_requested"])
                for b in ps["branches"]:
                    if b.get("target") == name or b["kind"] in {"human", "event"}:
                        for src in b.get("resumed_by", []):
                            if src["kind"] == "api" and src["ref"] in api_facts:
                                found.update(api_facts[src["ref"]].approvals_requested)
        if found:
            return sorted(found)
        frontier = nxt
    return []


# ------------------------------------------------------------------ static catalog (built once per process)
_STATIC: dict[str, Any] | None = None
_LOCK = threading.Lock()


def static_catalog() -> dict[str, Any]:
    global _STATIC
    with _LOCK:
        if _STATIC is None:
            _STATIC = _build_static()
        return _STATIC


def _build_static() -> dict[str, Any]:
    _load()
    from app.platform import flow_labels as L
    from app.platform import skills as skills_mod
    from app.platform.runtime import CAPABILITIES
    from app.platform.tools import TOOLS, ToolKind
    from app.platform.workflow import DEFINITIONS

    names = _agent_names()
    subs = _subscribers()
    apis = _api_endpoints()
    jobs = _jobs()
    reg = skills_mod.registry()

    # --- capabilities
    caps: dict[str, dict] = {}
    cap_facts: dict[str, Facts] = {}
    for c in CAPABILITIES.values():
        f = code_facts(c.handler)
        f.enqueues.discard(c.name)
        cap_facts[c.name] = f
    bound: dict[str, list[dict]] = defaultdict(list)
    for s in reg.skills.values():
        for b in s.meta.bindings:
            bound[b.capability].append({"id": s.id, "source": "binding", "purpose": b.purpose})
    for c in CAPABILITIES.values():
        f = cap_facts[c.name]
        skills_ = list(bound.get(c.name, []))
        for sid in sorted(f.skills - {x["id"] for x in skills_}):
            if sid in reg.skills:
                skills_.append({"id": sid, "source": "code", "purpose": None})
        tools_ = [{"id": t, "source": "code"} for t in sorted(f.tools) if t in TOOLS]
        for sk in skills_:
            s = reg.skills.get(sk["id"])
            for t in (s.meta.allowed_tools if s else []):
                if t not in {x["id"] for x in tools_}:
                    tools_.append({"id": t, "source": f"skill {sk['id']}"})
        if f.sends and "TL-PL-04" in TOOLS:
            tools_.append({"id": "TL-PL-04", "source": "execution service"})
        caps[c.name] = {
            "name": c.name, "agent_id": c.agent_id, "level": c.level, "timeout_s": c.timeout_s,
            "title": L.CAPABILITIES.get(c.name, {}).get("title") or c.name,
            "summary": L.CAPABILITIES.get(c.name, {}).get("summary"),
            "description": (c.description or "").split("\n")[0],
            "enqueues": sorted(f.enqueues), "events": [{"type": t, "producer": p} for t, p in sorted(f.events)],
            "workflow_starts": sorted(f.workflow_starts), "signals": sorted(f.signals),
            "approvals_requested": sorted(f.approvals_requested), "approvals_required": sorted(f.approvals_required),
            "external_sends": sorted(f.sends), "skills": skills_, "tools": tools_,
            "notifications": [{"kind": k, "audience": list(a)} for k, a in sorted(f.notifications)],
            "data": sorted({sch for m in f.models if (sch := _schema_of(m))}),
            "triggers": [],
        }

    # --- triggers of each capability (who enqueues it)
    def trig(cap: str, src: dict) -> None:
        if cap in caps and src not in caps[cap]["triggers"]:
            caps[cap]["triggers"].append(src)

    for s in subs:
        for cap in s["facts"].enqueues:
            trig(cap, _source("event", s["event_type"], L.event_label(s["event_type"])))
    for name, f in cap_facts.items():
        for cap in f.enqueues:
            trig(cap, _source("capability", name, caps[name]["title"], caps[name]["agent_id"]))
    for a in apis:
        for cap in a["facts"].enqueues:
            trig(cap, _source("api", f"{a['method']} {a['path']}", L.api_label(a["name"], a["method"], a["path"])))
    for j in jobs:
        for cap in j["facts"].enqueues:
            trig(cap, _source("job", j["id"], f"{j['id']} {j['name']}"))

    # --- workflows
    starters: dict[str, list[dict]] = defaultdict(list)
    for name, f in cap_facts.items():
        for wf in f.workflow_starts:
            starters[wf].append(_source("capability", name, caps[name]["title"], caps[name]["agent_id"]))
    for a in apis:
        for wf in a["facts"].workflow_starts:
            starters[wf].append(_source("api", f"{a['method']} {a['path']}", L.api_label(a["name"], a["method"], a["path"])))

    signal_sources: dict[str, list[dict]] = defaultdict(list)
    for name, f in cap_facts.items():
        for k in f.signals:
            signal_sources[k].append(_source("capability", name, caps[name]["title"], caps[name]["agent_id"]))
    for s in subs:
        for k in s["facts"].signals:
            signal_sources[k].append(_source("event", s["event_type"], L.event_label(s["event_type"])))
    for a in apis:
        for k in a["facts"].signals:
            signal_sources[k].append(_source("api", f"{a['method']} {a['path']}", L.api_label(a["name"], a["method"], a["path"])))
    for j in jobs:
        for k in j["facts"].signals:
            signal_sources[k].append(_source("job", j["id"], f"{j['id']} {j['name']}"))

    workflows = []
    for d in DEFINITIONS.values():
        steps = []
        owner_agents: set[str] = set()
        for step_name, fn in d.steps.items():
            branches, scaps = _step_branches(fn)
            lab = L.STEPS.get(d.name, {}).get(step_name, {})
            for b in branches:
                b["label"] = L.branch_label(d.name, step_name, b)
                if b.get("key"):
                    b["key_label"] = L.WAIT_KEYS.get(b["key"])
                    b["resumed_by"] = signal_sources.get(b["key"], [])
            steps.append({"name": step_name, "label": lab.get("label") or step_name.replace("_", " ").capitalize(),
                          "description": lab.get("description"), "kind": _step_kind(branches),
                          "capabilities": sorted(scaps), "agents": sorted({CAPABILITIES[c].agent_id for c in scaps}),
                          "branches": branches})
        for s in starters.get(d.name, []):
            if s["agent"]:
                owner_agents.add(s["agent"])
        wl = L.WORKFLOWS.get(d.name, {})
        workflows.append({"id": d.name, "title": wl.get("title") or d.name, "summary": wl.get("summary"),
                          "owner_agent": sorted(owner_agents)[0] if owner_agents else None, "first": d.first,
                          "started_by": starters.get(d.name, []), "steps": steps})

    # --- events
    ev: dict[str, dict] = {}

    def event(t: str) -> dict:
        return ev.setdefault(t, {"type": t, "label": L.event_label(t), "producers": [], "subscribers": []})

    for name, f in cap_facts.items():
        for t, p in f.events:
            event(t)["producers"].append(_source("capability", name, caps[name]["title"], p if p != "?" else caps[name]["agent_id"]))
    for a in apis:
        for t, p in a["facts"].events:
            event(t)["producers"].append(_source("api", f"{a['method']} {a['path']}", L.api_label(a["name"], a["method"], a["path"]), p))
    for mod, where in _platform_publishers():
        for fn in _module_functions(mod):
            tree = _source_tree(fn)
            for n in ast.walk(tree) if tree else []:
                if isinstance(n, ast.Call) and _call_name(n) == "publish":
                    for t in _consts(_arg(n, 1, "event_type")):
                        src = _source("platform", f"{mod.__name__}.{fn.__name__}", where)
                        if "." in t and src not in event(t)["producers"]:
                            event(t)["producers"].append(src)
    for s in subs:
        f = s["facts"]
        event(s["event_type"])["subscribers"].append({
            "name": s["name"], "summary": s["doc"], "enqueues": sorted(f.enqueues), "signals": sorted(f.signals),
            "notifications": [{"kind": k, "audience": list(a)} for k, a in sorted(f.notifications)]})

    # --- tools
    tool_users: dict[str, list[str]] = defaultdict(list)
    for name, c in caps.items():
        for t in c["tools"]:
            tool_users[t["id"]].append(name)
    tool_skills: dict[str, list[str]] = defaultdict(list)
    for s in reg.skills.values():
        for t in s.meta.allowed_tools:
            tool_skills[t].append(s.id)
    send_actions = sorted({ap for f in cap_facts.values() for ap in f.sends})
    tools = []
    for t in sorted(TOOLS.values(), key=lambda x: x.id):
        f = code_facts(t.fn)
        validation = t.effect.value == "read" and any(h in t.name for h in VALIDATION_TOOL_HINTS)
        classification = "action" if t.effect.value != "read" else "validation" if validation else "read"
        approval_actions = send_actions if t.id == "TL-PL-04" else []
        tools.append({
            "id": t.id, "name": t.name, "kind": t.kind.value, "effect": t.effect.value, "classification": classification,
            "agents": sorted(t.agents), "timeout_s": t.timeout_s, "retry_attempts": t.retry.attempts,
            "description": L.TOOLS.get(t.id) or (t.description or "").split("\n")[0] or None,
            "inputs": _tool_signature(t.fn), "outputs": _tool_outputs(t.fn),
            "model_callable": t.kind is ToolKind.LLM, "execution_service_only": t.kind is ToolKind.EXEC,
            "approval_controlled": bool(approval_actions), "approval_actions": approval_actions,
            "external": t.effect.value == "write_external",
            "data": sorted({sch for m in f.models if (sch := _schema_of(m))}),
            "used_by": sorted(set(tool_users.get(t.id, []))), "skills": sorted(tool_skills.get(t.id, [])),
        })

    # --- skills (front matter only)
    skills_out = []
    for s in sorted(reg.skills.values(), key=lambda x: x.id):
        m = s.meta
        skills_out.append({
            "id": s.id, "name": m.name, "version": m.version, "kind": m.kind, "ai_powered": m.kind == "instruction",
            "description": m.description, "agents": list(m.agents), "owner": m.owner, "required": m.required,
            "capabilities": sorted({b.capability for b in m.bindings}), "purposes": [b.purpose for b in m.bindings if b.purpose],
            "always_include_for": list(m.always_include_for), "includes": list(m.includes),
            "allowed_tools": list(m.allowed_tools), "approval_actions": list(m.approval_actions),
            "model_alias": m.model_alias, "allowed_model_aliases": list(m.allowed_model_aliases),
            "fallback_aliases": list(m.fallback_aliases), "output_fields": _output_fields(m.output_model),
            "templates": len(m.templates), "references": len(m.references),
        })

    # --- approvals: who requests them, which actions they gate
    aps: dict[str, dict] = {}

    def ap(a: str) -> dict:
        return aps.setdefault(a, {"action": a, "label": L.APPROVALS.get(a, a), "requested_by": [], "gates": []})

    for name, f in cap_facts.items():
        for a in f.approvals_requested:
            ap(a)["requested_by"].append(_source("capability", name, caps[name]["title"], caps[name]["agent_id"]))
        for a in f.approvals_required:
            ap(a)["gates"].append(_source("capability", name, caps[name]["title"], caps[name]["agent_id"]))
    for a_ in apis:
        for a in a_["facts"].approvals_requested:
            ap(a)["requested_by"].append(_source("api", f"{a_['method']} {a_['path']}", L.api_label(a_["name"], a_["method"], a_["path"])))
    api_facts = {f"{a['method']} {a['path']}": a["facts"] for a in apis}
    for wf in workflows:
        for st in wf["steps"]:
            if st["kind"] == "approval":
                st["approvals"] = _step_approvals(wf, st["name"], caps, api_facts)
                for a in st["approvals"]:
                    ap(a)["gates"].append(_source("workflow_step", f"{wf['id']}:{st['name']}", f"{wf['id']} · {st['label']}"))
    # console actions that move a waiting workflow straight to a step (resubmission, edit after approval or send)
    for wf in workflows:
        names_ = {s["name"]: s for s in wf["steps"]}
        wf["manual_resumes"] = []
        for a_ in apis:
            for to, kind, key in sorted(a_["facts"].jumps):
                if to not in names_:
                    continue
                if key:
                    frm = [s["name"] for s in wf["steps"] if any(b.get("key") == key for b in s["branches"])]
                else:
                    apr_steps = [s for s in wf["steps"] if s["kind"] == "approval"] if kind == "approval" else []
                    same = [s["name"] for s in apr_steps if set(s.get("approvals", [])) & a_["facts"].approvals_requested]
                    frm = same or [s["name"] for s in apr_steps]
                if frm:
                    wf["manual_resumes"].append({"from": frm, "to": to, "wait_kind": kind or None, "key": key or None,
                                                 "source": _source("api", f"{a_['method']} {a_['path']}",
                                                                   L.api_label(a_["name"], a_["method"], a_["path"]))})

    # --- agents
    agents = []
    for aid, nm in names.items():
        own_caps = sorted(c for c, v in caps.items() if v["agent_id"] == aid)
        lab = L.AGENTS.get(aid, {})
        trig_srcs = []
        for c in own_caps:
            for t in caps[c]["triggers"]:
                if t["agent"] != aid and t not in trig_srcs:
                    trig_srcs.append(t)
        # agents this one exchanges work with: capabilities it enqueues (directly or from its workflows' steps), the
        # agents whose events or capabilities trigger it, and the owners of the capabilities its workflows call
        related = {caps[e]["agent_id"] for c in own_caps for e in caps[c]["enqueues"]}
        related |= {caps[c]["agent_id"] for w in workflows if w["owner_agent"] == aid for s in w["steps"] for c in s["capabilities"]}
        related |= {t["agent"] for t in trig_srcs if t["agent"]}
        related |= {p["agent"] for t in trig_srcs if t["kind"] == "event" for p in ev.get(t["ref"], {}).get("producers", [])
                    if p.get("agent")}
        # and the inverse: agents that request this one's capabilities (enqueue, or from their workflows' steps), and
        # the agents whose subscriptions queue work on this one's events
        related |= {v["agent_id"] for v in caps.values() if set(v["enqueues"]) & set(own_caps)}
        related |= {w["owner_agent"] for w in workflows for s in w["steps"] if set(s["capabilities"]) & set(own_caps)}
        related |= {caps[n]["agent_id"] for c in own_caps for e in caps[c]["events"]
                    for sub in ev.get(e["type"], {}).get("subscribers", []) for n in sub.get("enqueues", []) if n in caps}
        agents.append({
            "id": aid, "name": nm, "label": lab.get("label") or nm, "purpose": lab.get("purpose"),
            "kind": "assistant" if aid in ASSISTANTS else "restricted_interface", "stub": aid not in ASSISTANTS,
            "capabilities": own_caps,
            "workflows": sorted(w["id"] for w in workflows if w["owner_agent"] == aid),
            "skills": sorted({s["id"] for c in own_caps for s in caps[c]["skills"]}
                             | {s["id"] for s in skills_out if aid in s["always_include_for"]}),
            "tools": sorted({t.id for t in TOOLS.values() if aid in t.agents}),
            "triggers": trig_srcs,
            "data": sorted({d for c in own_caps for d in caps[c]["data"]}),
            "related_agents": sorted(related - {aid}),
        })

    jobs_out = [{"id": j["id"], "name": j["name"], "every_s": j["every_s"], "at_ist": j["at_ist"],
                 "enqueues": sorted(j["facts"].enqueues), "signals": sorted(j["facts"].signals)} for j in jobs]

    return {
        "agents": agents, "capabilities": [caps[k] for k in sorted(caps)], "skills": skills_out, "tools": tools,
        "workflows": workflows, "events": [ev[k] for k in sorted(ev)],
        "signals": {k: v for k, v in sorted(signal_sources.items())},
        "approvals": [aps[k] for k in sorted(aps)], "jobs": jobs_out,
        "schemas": L.SCHEMAS,
    }


# ------------------------------------------------------------------ per-request part (environment, policy, figures)
def environment() -> dict[str, Any]:
    from app.core.config import get_settings
    from app.platform import masterdata

    s = get_settings()
    return {
        "app_env": s.app_env, "standalone": masterdata.standalone(), "llm_mode": s.llm_mode or "mock",
        "llm_runtime": s.llm_runtime, "mail_mode": s.mail_mode, "outlook_enabled": bool(s.outlook_enabled),
        "external_send_allowed": bool(s.allow_external_send),
        # ERP is not applicable: there is no live adapter (DP-01/DP-02); fixture mode only outside live profiles.
        "erp": "not_applicable" if masterdata.standalone() else s.erp_mode,
    }


def _stats(db: Session) -> dict[str, Any]:
    from app.models.platform import SkillControl, SkillExecution, Task, ToolCall

    out: dict[str, Any] = {"capabilities": defaultdict(lambda: {"tasks": {}}), "tools": {}, "skills": {}}
    for cap, st, n in db.execute(select(Task.capability, Task.status, func.count(Task.id)).group_by(Task.capability, Task.status)):
        out["capabilities"][cap]["tasks"][st] = n
    last_task = (select(Task.capability, Task.status, Task.finished_at, Task.created_at,
                        func.row_number().over(partition_by=Task.capability, order_by=Task.created_at.desc()).label("rn"))
                 .subquery())
    for cap, st, fin, cre, _ in db.execute(select(last_task).where(last_task.c.rn == 1)):
        out["capabilities"][cap].update({"last_status": st, "last_at": (fin or cre).isoformat() if (fin or cre) else None})
    for tid, st, n in db.execute(select(ToolCall.tool_id, ToolCall.status, func.count(ToolCall.id)).group_by(ToolCall.tool_id, ToolCall.status)):
        out["tools"].setdefault(tid, {"calls": {}})["calls"][st] = n
    last_tool = (select(ToolCall.tool_id, ToolCall.status, ToolCall.error_code, ToolCall.created_at,
                        func.row_number().over(partition_by=ToolCall.tool_id, order_by=ToolCall.id.desc()).label("rn")).subquery())
    for tid, st, code, at, _ in db.execute(select(last_tool).where(last_tool.c.rn == 1)):
        out["tools"].setdefault(tid, {"calls": {}}).update({"last_status": st, "last_error_code": code,
                                                            "last_at": at.isoformat() if at else None})
    for sid, st, n in db.execute(select(SkillExecution.skill_id, SkillExecution.status, func.count(SkillExecution.id))
                                 .group_by(SkillExecution.skill_id, SkillExecution.status)):
        out["skills"].setdefault(sid, {"executions": {}})["executions"][st] = n
    last_sk = (select(SkillExecution.skill_id, SkillExecution.status, SkillExecution.created_at,
                      func.row_number().over(partition_by=SkillExecution.skill_id, order_by=SkillExecution.id.desc()).label("rn")).subquery())
    for sid, st, at, _ in db.execute(select(last_sk).where(last_sk.c.rn == 1)):
        out["skills"].setdefault(sid, {"executions": {}}).update({"last_status": st, "last_at": at.isoformat() if at else None})
    for ctl in db.execute(select(SkillControl)).scalars():
        out["skills"].setdefault(ctl.skill_id, {"executions": {}}).update({"enabled": ctl.enabled})
    return out


def _availability(env: dict, db: Session) -> dict[str, dict]:
    """Operational availability of capabilities and tools: pauses, emergency stop, configuration."""
    from app.platform import controls
    from app.platform.runtime import CAPABILITIES

    out = {}
    for c in CAPABILITIES.values():
        why = controls.is_paused(db, c.agent_id, c.name)
        out[c.name] = {"status": "paused" if why else "available", "note": why}
    out["TL-PR-14"] = {"status": "not_available", "note": "ERP is not applicable: no ERP is connected (standalone operation)"}
    mode = env["mail_mode"]
    out["TL-PL-04"] = {"status": "available",
                       "note": ("Outlook mailbox" if mode == "outlook" else "SMTP" if mode == "smtp" else "Mail simulator (no real send)")
                       + ("" if env["external_send_allowed"] else "; external sending is off")}
    return out


def catalog(db: Session, *, include_policy: bool) -> dict[str, Any]:
    """The catalog for one request: the static part plus environment, availability, approval roles and figures."""
    from app.platform import policies

    base = static_catalog()
    env = environment()
    st = _stats(db)
    avail = _availability(env, db)
    caps = [{**c, "stats": st["capabilities"].get(c["name"], {"tasks": {}}), "availability": avail.get(c["name"])}
            for c in base["capabilities"]]
    tools = [{**t, "stats": st["tools"].get(t["id"], {"calls": {}}),
              "availability": avail.get(t["id"], {"status": "available", "note": None})} for t in base["tools"]]
    skills_ = [{**s, "stats": {k: v for k, v in st["skills"].get(s["id"], {"executions": {}}).items() if k != "enabled"},
                "enabled": st["skills"].get(s["id"], {}).get("enabled", True)} for s in base["skills"]]
    approvals_ = []
    matrix = policies.get(db, "approval_matrix") if include_policy else {}
    for a in base["approvals"]:
        roles = None
        if include_policy:
            rule = policies.communication_rule(db, a["action"])
            roles = {"communication": rule["roles"]} if rule else {b: v for b, v in (matrix.get(a["action"]) or {}).items()}
        approvals_.append({**a, "roles": roles})
    return {**base, "environment": env, "capabilities": caps, "tools": tools, "skills": skills_, "approvals": approvals_}
