"""Concurrency guarantees that only matter on PostgreSQL (several workers / replicas sharing one database).

The harness is PostgreSQL-only (ADR-014), so these always run.
Each test uses real threads with their own sessions and connections, unlike the inline-drained scenario tests.
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import func, select

from app.db import SessionLocal


THREADS = 8


def _parallel(fn, n=THREADS):
    barrier = threading.Barrier(n)

    def run(i):
        barrier.wait()
        return fn(i)

    with ThreadPoolExecutor(n) as ex:
        return list(ex.map(run, range(n)))


def test_ids_unique_and_gapless_under_concurrency(fresh_db):
    from app.platform.ids import next_id

    def alloc(_):
        out = []
        for _ in range(25):
            with SessionLocal() as db:
                out.append(next_id(db, "TST", 2099))  # first use of this prefix/year races on the insert
                db.commit()
        return out

    ids = [i for chunk in _parallel(alloc) for i in chunk]
    nums = sorted(int(i.rsplit("-", 1)[1]) for i in ids)
    assert nums == list(range(1, THREADS * 25 + 1))


def test_task_claim_is_exclusive(fresh_db):
    from app.main import load_agents
    from app.models.platform import Task
    from app.platform import runtime

    load_agents()
    with SessionLocal() as db:
        ids = [runtime.enqueue(db, "PRC.SUPPLIER_LOOKUP", {"n": i}, idempotency_key=f"pg-claim-{i}").id for i in range(40)]
        db.commit()

    def claimer(i):
        got = []
        while (tid := runtime._claim(f"w{i}")) is not None:
            got.append(tid)
        return got

    claimed = [t for chunk in _parallel(claimer) for t in chunk]
    mine = [t for t in claimed if t in set(ids)]
    assert sorted(mine) == sorted(ids), "every task claimed exactly once"
    with SessionLocal() as db:
        rows = db.execute(select(Task).where(Task.id.in_(ids))).scalars().all()
        assert all(r.attempts == 1 and r.status == "in_progress" for r in rows)
        assert len({r.lease_owner for r in rows}) > 1, "work was spread over several workers"


def test_job_lock_allows_one_runner(fresh_db):
    from app.platform.scheduler import Job, run_job

    runs = []

    def fn():
        runs.append(1)
        time.sleep(0.5)
        return "done"

    job = Job("JOB-PGT", "pg test", 60, None, fn)
    results = _parallel(lambda i: run_job(job, owner=f"replica-{i}"))
    assert results.count("done") == 1 and results.count("locked") == THREADS - 1
    assert len(runs) == 1
    assert run_job(job, owner="replica-0") == "done", "lease released after the run"


def test_audit_chain_intact_under_concurrent_writers(fresh_db):
    from app.models.platform import AuditLog
    from app.platform import audit

    with SessionLocal() as db:
        before = db.execute(select(func.count()).select_from(AuditLog)).scalar_one()

    def write(i):
        for k in range(10):
            with SessionLocal() as db:
                audit.record(db, "system", "pg.concurrency", "test", f"{i}-{k}")
                db.commit()

    _parallel(write)
    with SessionLocal() as db:
        assert db.execute(select(func.count()).select_from(AuditLog)).scalar_one() == before + THREADS * 10
        assert audit.verify_chain(db) == (True, None)


def test_decimal_scale_round_trips(fresh_db):
    """Unconstrained NUMERIC keeps the written scale (528.0000 stays 528.0000), so values, API output and
    approval content hashes are the same as on SQLite and do not change after a reload."""
    from decimal import Decimal

    from app.models.platform import Sequence  # noqa: F401  (registry populated)
    from app.db import Base

    checked = 0
    with SessionLocal() as db:
        for mapper in Base.registry.mappers:
            cls = mapper.class_
            cols = [c.key for c in cls.__table__.columns if type(c.type).__name__ == "DecimalType"]
            if not cols:
                continue
            for row in db.execute(select(cls).limit(5)).scalars():
                for k in cols:
                    v = getattr(row, k)
                    if isinstance(v, Decimal):
                        checked += 1
                        assert -v.as_tuple().exponent <= 4, f"{cls.__name__}.{k} read back as {v}"
    assert checked > 20, "seed data provides decimal values to check"


def test_retry_of_failed_send_sends_once(fresh_db):
    """Two workers retrying the same failed execution_key at once: exactly one message leaves."""
    from app.models.platform import Execution, MailMessage
    from app.platform import execution, mail

    key = "pg-test|QUO-X|v1"
    with SessionLocal() as db:
        db.add(Execution(id="EXE-2099-000001", execution_key=key, action_type="quotation.send", artifact_id="QUO-X",
                         artifact_version=1, recipient="buyer@customer.example", status="failed", attempts=1))
        db.commit()

    def send(i):
        with SessionLocal() as db:
            out = mail.OutboundMail("sales", "buyer@customer.example", "PG concurrency check", "body", None, None)
            r = execution.execute_send(db, action_type="quotation.send", approval_action=None, approval_id=None,
                                       artifact_id="QUO-X", artifact_version=1, execution_key=key, out=out,
                                       agent_id="AG-02", capability="SALES.SEND_QUOTATION")
            time.sleep(0.2)  # hold the transaction open while the others try
            db.commit()
            return r.duplicate

    dups = _parallel(send, 4)
    assert dups.count(False) == 1 and dups.count(True) == 3
    with SessionLocal() as db:
        n = db.execute(select(func.count()).select_from(MailMessage).where(MailMessage.subject == "PG concurrency check")).scalar_one()
        assert n == 1


def test_parallel_tasks_wake_workflow_exactly_once(fresh_db):
    """Both peer tasks of a workflow finish at the same moment in different workers: the workflow resumes once."""
    from app.main import load_agents
    from app.models.platform import Workflow
    from app.platform import runtime, workflow
    from app.platform.envelope import ok

    load_agents()
    gate = threading.Barrier(2)
    resumed: list[str] = []

    @runtime.capability("TST.PARALLEL", "AG-02", "L1", timeout_s=30)
    def _noop(ctx):
        gate.wait(timeout=10)  # both handlers finish together
        return ok("AG-02", "TST.PARALLEL", "done")

    def fan_out(ctx):
        ids = [runtime.enqueue(ctx.db, "TST.PARALLEL", {"i": i}, workflow_id=ctx.wf.id).id for i in range(2)]
        return workflow.WaitTasks(ids, "join")

    def join(ctx):
        resumed.append(ctx.wf.id)
        return workflow.Finish()

    workflow.define("TST-PAR", "fan_out", {"fan_out": fan_out, "join": join})
    try:
        for _ in range(5):
            gate.reset()
            with SessionLocal() as db:
                wf_id = workflow.start(db, "TST-PAR", {}).id
                db.commit()
            tids = [runtime._claim("w-a"), runtime._claim("w-b")]
            _parallel(lambda i, t=tids: runtime.run_task(t[i], f"w-{i}"), 2)
            with SessionLocal() as db:
                assert db.get(Workflow, wf_id).status == "completed"
            assert resumed.count(wf_id) == 1
    finally:
        runtime.CAPABILITIES.pop("TST.PARALLEL", None)
        workflow.DEFINITIONS.pop("TST-PAR", None)


def test_sla_watcher_notifies_each_breach_once_under_concurrency(fresh_db):
    """Stage 2 SLA: several replicas running the JOB-05 watcher at once stamp and notify an overdue task once
    (SELECT ... FOR UPDATE SKIP LOCKED on the open deadlines)."""
    from datetime import timedelta

    from app.core.timeutil import now
    from app.models.platform import Notification, Task
    from app.platform import sla

    with SessionLocal() as db:
        for i in range(5):
            db.add(Task(id=f"TSK-SLA-{i}", agent_id="AG-02", capability="SALES.EXTRACT_ENQUIRY", status="created",
                        input={}, sla_due_at=now() - timedelta(minutes=1)))
        db.commit()

    def run(_):
        with SessionLocal() as db:
            n = sla.check(db)
            db.commit()
            return n

    assert sum(_parallel(run)) == 5
    with SessionLocal() as db:
        keys = db.execute(select(Notification.dedupe_key).where(Notification.kind.in_(["sla_breach", "sla_escalation"]))).scalars().all()
        assert len(keys) == len(set(keys)) == 10  # per task: sales_exec role (no owner) + sales_head supervisor
