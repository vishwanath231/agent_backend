"""Scheduled jobs JOB-01..14 with DB job locks (one runner per job even with several replicas)."""
from __future__ import annotations

import logging
import os
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.config import get_settings
from app.core.timeutil import IST, aware, now, today_ist
from app.db import SessionLocal
from app.platform import audit
from app.models.platform import Approval, JobLock

log = logging.getLogger(__name__)


@dataclass
class Job:
    id: str
    name: str
    every_s: int | None  # interval jobs
    at_ist: tuple[int, int] | None  # daily jobs (hh, mm) IST
    fn: Callable[[], str]


def j_mail_poll() -> str:
    """JOB-01: Outlook mailbox poll (PROPOSED, B-04). A no-op unless OUTLOOK_ENABLED and a mailbox is connected."""
    from app.platform import outlook

    if not outlook.configured():
        return "outlook not enabled"
    with SessionLocal() as db:
        try:
            detail = outlook.poll(db)
        except Exception:
            db.commit()  # keep last_error / status on the connection row
            raise
        db.commit()
    return detail


def j_followups() -> str:
    from app.models.sales import Followup
    from app.platform.runtime import PRIORITY, enqueue

    n = 0
    with SessionLocal() as db:
        for f in db.execute(select(Followup).where(Followup.status == "scheduled", Followup.due_date <= today_ist())).scalars():
            enqueue(db, "SALES.FOLLOWUP_DRAFT", {"followup_id": f.id}, priority=PRIORITY["scheduled"], idempotency_key=f"fupd|{f.id}")
            n += 1
        db.commit()
    return f"{n} follow-up draft task(s)"


def j_rfq_due() -> str:
    from app.models.procurement import Rfq
    from app.platform import workflow
    from app.platform.runtime import PRIORITY, enqueue

    from app.agents.procurement import supplier_followups

    n = 0
    with SessionLocal() as db:
        closed = supplier_followups.reconcile(db)  # S-3: drop reminders/follow-ups that are no longer needed
        for r in db.execute(select(Rfq).where(Rfq.status == "open")).scalars():
            if r.due_date and r.due_date < today_ist():
                workflow.signal(db, f"rfq.quotes_complete:{r.id}", {"reason": "due date passed"})
                n += 1
            else:
                enqueue(db, "PRC.REMIND_SUPPLIER", {"rfq_id": r.id}, priority=PRIORITY["scheduled"], idempotency_key=f"rem|{r.id}|{today_ist()}")
        db.commit()
    return f"{n} RFQ(s) closed for comparison; {closed} supplier follow-up(s) no longer needed"


def j_po_eta() -> str:
    from app.models.procurement import PurchaseOrder
    from app.platform import notifications

    n = 0
    with SessionLocal() as db:
        for po in db.execute(select(PurchaseOrder).where(PurchaseOrder.status.in_(["sent", "confirmed"]))).scalars():
            due = po.eta or po.committed_date
            if due and due < today_ist():
                po.status = "unconfirmed" if po.status == "sent" else "delayed"
                notifications.notify(db, role="purchase_exec", kind="eta_missed", title=f"{po.id} ETA {due} missed",
                                     link=f"/procurement/purchase-orders/{po.id}", dedupe_key=f"etam|{po.id}|{due}")
                n += 1
        db.commit()
    return f"{n} PO(s) past ETA"


def j_approvals() -> str:
    """JOB-05 approval expiry and SLA watcher (implementation doc: "Expire approvals, SLA breach notifications")."""
    from app.platform import approvals, sla

    n = 0
    with SessionLocal() as db:
        for a in db.execute(select(Approval).where(Approval.status == "pending")).scalars():
            if approvals.expire_if_due(db, a):
                n += 1
        db.commit()
    with SessionLocal() as db:
        b = sla.check(db)
        db.commit()
    return f"{n} approval(s) expired; {b} SLA breach(es) notified"


def j_policy_activation() -> str:
    """S-5: apply scheduled policy versions whose effective time has come (re-derives pending approvals)."""
    from app.platform import policies

    with SessionLocal() as db:
        done = policies.activate_due(db)
        db.commit()
    return f"{len(done)} policy version(s) activated" + (f": {', '.join(done)}" if done else "")


def j_report(cap: str, kind: str) -> Callable[[], str]:
    def run() -> str:
        from app.platform.runtime import PRIORITY, enqueue

        with SessionLocal() as db:
            enqueue(db, cap, {"kind": kind}, priority=PRIORITY["scheduled"], idempotency_key=f"{cap}|{kind}|{today_ist()}")
            db.commit()
        return "queued"

    return run


def j_daily_summaries() -> str:
    """JOB-08 19:00 IST (implementation doc, DOCUMENTED P-02 §10): one Daily Activity Summary per agent, including the
    AG-04 evening summary. Idempotent per agent and day (task idempotency key + stored artifact)."""
    a = j_report("SALES.REPORT_PIPELINE", "summary")()
    b = j_report("PRC.REPORT_DAILY", "summary")()
    return f"AG-02 {a}; AG-04 {b}"


def j_quote_validity() -> str:
    """JOB-10 (SA-BR-03): quotations past validity expire. Their pending approvals (AP-QUO-SEND, AP-DISC, AP-DEL-COMMIT)
    expire with them through the approval engine, so nothing can be approved and sent for an expired offer."""
    from app.models.sales import Quotation
    from app.platform import approvals

    n = a = 0
    with SessionLocal() as db:
        for q in db.execute(select(Quotation).where(Quotation.status.in_(["sent", "approved", "draft", "pending_approval"]))).scalars():
            if q.valid_until and q.valid_until < today_ist():
                q.status = "expired"
                q.row_version += 1
                audit.record(db, "system", "quotation.expired", "quotation", q.id, {"valid_until": q.valid_until.isoformat()})
                for apr in db.execute(select(Approval).where(Approval.artifact_type == "quotation", Approval.artifact_id == q.id,
                                                             Approval.status == "pending").with_for_update()).scalars():
                    a += approvals.expire(db, apr, f"quotation validity ended {q.valid_until.isoformat()} (SA-BR-03)")
                n += 1
        db.commit()
    return f"{n} quotation(s) expired; {a} pending approval(s) expired with them"


def j_supplier_perf() -> str:
    from app.agents.procurement import service
    from app.models.procurement import Supplier

    with SessionLocal() as db:
        ids = [s.id for s in db.execute(select(Supplier)).scalars()]
        for sid in ids:
            service.compute_performance(db, sid)
        db.commit()
    return f"{len(ids)} supplier(s) recomputed"


def j_leases() -> str:
    from app.platform import runtime, workflow

    n = runtime.recover_leases()
    with SessionLocal() as db:
        w = workflow.wake_timeouts(db)
        db.commit()
    return f"{n} lease(s) recovered; {w} workflow timeout(s)"


def j_retention() -> str:
    from app.models.platform import IdempotencyRecord, UserSession

    with SessionLocal() as db:
        cutoff = now() - timedelta(hours=24)
        for r in db.execute(select(IdempotencyRecord)).scalars():
            if aware(r.created_at) < cutoff:
                db.delete(r)
        for s in db.execute(select(UserSession)).scalars():
            if aware(s.expires_at) < now():
                db.delete(s)
        db.commit()
    return "idempotency keys and expired sessions purged (business data retention: OQ-28)"


def j_audit_verify() -> str:
    """JOB-15 (production readiness, P-04 §8 tamper evidence): recompute the audit hash chain daily. A broken chain fails
    the job (last_status=error), notifies auditors and administrators, and raises the AUDIT_CHAIN_BROKEN alert."""
    from app.platform import ops

    with SessionLocal() as db:
        return ops.verify_audit_chain(db)


JOBS = [
    Job("JOB-01", "mail poll (Outlook)", get_settings().outlook_poll_seconds, None, j_mail_poll),
    Job("JOB-02", "follow-ups due", 900, None, j_followups),
    Job("JOB-03", "RFQ due watcher", 3600, None, j_rfq_due),
    Job("JOB-04", "PO ETA check", None, (7, 0), j_po_eta),
    Job("JOB-05", "approval expiry and SLA watcher", 300, None, j_approvals),
    Job("JOB-06", "daily pipeline", None, (8, 0), j_report("SALES.REPORT_PIPELINE", "pipeline")),
    Job("JOB-07", "pending RFQ/PO report", None, (8, 0), j_report("PRC.REPORT_DAILY", "pending")),
    Job("JOB-08", "daily activity summaries AG-02 + AG-04 (P-02 §10)", None, (19, 0), j_daily_summaries),
    Job("JOB-10", "quote validity expiry", None, (0, 30), j_quote_validity),
    Job("JOB-11", "supplier performance", None, (1, 0), j_supplier_perf),
    Job("JOB-12", "lease recovery / peer timeouts", 60, None, j_leases),
    Job("JOB-13", "retention", None, (2, 0), j_retention),
    Job("JOB-14", "scheduled policy activation (S-5)", 60, None, j_policy_activation),
    Job("JOB-15", "audit chain verification", None, (3, 0), j_audit_verify),
]
# JOB-01 polls the Outlook mailbox when one is connected; the simulator/.eml path needs no poll.
# JOB-09 (retrieval index refresh) is not built: similar-quote retrieval SA-FR-31 is P3/PROPOSED.


def _gated(job: Job) -> bool:
    """True = skip the job this pass. JOB-01 waits for a connected console when MAIL_POLL_REQUIRES_PRESENCE is on
    (the scheduler loop only: a manual run is never gated). It is due as usual again once someone connects."""
    if job.id != "JOB-01" or not get_settings().mail_poll_requires_presence:
        return False
    from app.platform import presence

    return presence.count() == 0


def _due(job: Job, lock: JobLock | None) -> bool:
    last = aware(lock.last_run_at) if lock and lock.last_run_at else None
    if job.every_s:
        return last is None or (now() - last).total_seconds() >= job.every_s
    h, m = job.at_ist
    t = now().astimezone(IST)
    scheduled = t.replace(hour=h, minute=m, second=0, microsecond=0)
    return t >= scheduled and (last is None or last.astimezone(IST) < scheduled)


OWNER = f"{socket.gethostname()}:{os.getpid()}"


def _lock_row(db, job_id: str) -> JobLock:
    """Row-lock the job's lock record (insert-if-missing, then SELECT ... FOR UPDATE)."""
    db.execute(pg_insert(JobLock).values(job_id=job_id).on_conflict_do_nothing(index_elements=["job_id"]))
    return db.execute(select(JobLock).where(JobLock.job_id == job_id).with_for_update()).scalar_one()


def run_job(job: Job, owner: str | None = None) -> str:
    """Run one job if no other runner (any process, any replica) holds its lease."""
    owner = owner or OWNER
    with SessionLocal() as db:
        lock = _lock_row(db, job.id)
        if lock.locked_until and aware(lock.locked_until) > now():
            db.rollback()
            return "locked"
        lock.locked_by, lock.locked_until = owner, now() + timedelta(minutes=10)
        db.commit()
    try:
        detail, status = job.fn(), "ok"
    except Exception as exc:  # noqa: BLE001
        log.exception("job %s failed", job.id)
        detail, status = str(exc), "error"
    with SessionLocal() as db:
        lock = db.get(JobLock, job.id)
        lock.locked_until, lock.last_run_at, lock.last_status, lock.last_detail = None, now(), status, detail[:1000]
        db.commit()
    return detail


class Scheduler:
    def __init__(self, tick_s: float = 15):
        self.tick_s = tick_s
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._th: threading.Thread | None = None
        # time.monotonic() at which the most recently COMPLETED pass started (-inf = none yet)
        self.last_pass_started = float("-inf")

    def start(self) -> None:
        self._th = threading.Thread(target=self._loop, daemon=True, name="scheduler")
        self._th.start()

    def poke(self) -> float:
        """Start a pass now instead of at the next tick. Returns a mark for pass_done_since()."""
        mark = time.monotonic()
        self._wake.set()
        return mark

    def pass_done_since(self, mark: float) -> bool:
        """True once a pass that started at or after `mark` has completed (every due job of that pass has run)."""
        return self.last_pass_started >= mark

    def stop(self, timeout_s: float = 10) -> None:
        """Stop after the job that is running (if any); a job cut short keeps its lock for at most 10 minutes."""
        self._stop.set()
        self._wake.set()
        if self._th:
            self._th.join(timeout=timeout_s)
            if self._th.is_alive():
                log.warning("scheduler: a job was still running at shutdown; its lock expires on its own")

    def alive(self) -> bool:
        return bool(self._th and self._th.is_alive())

    def _loop(self) -> None:
        while not self._stop.is_set():
            started = time.monotonic()
            for job in JOBS:
                try:
                    if _gated(job):
                        continue
                    with SessionLocal() as db:
                        lock = db.get(JobLock, job.id)
                    if _due(job, lock):
                        run_job(job)
                except Exception:  # noqa: BLE001
                    log.exception("scheduler error")
            self.last_pass_started = started
            self._wake.wait(self.tick_s)
            self._wake.clear()  # a poke during the wait is consumed here; the next pass starts after it
