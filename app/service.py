"""Run task workers and/or the scheduler as their own process (production readiness R-10).

    python -m app.service worker      # task workers only (scale: more processes; SKIP LOCKED claiming)
    python -m app.service scheduler   # scheduled jobs only (several are safe: DB job locks; one is enough)
    python -m app.service all         # both

By default the API process runs both in-process (RUN_WORKERS / RUN_SCHEDULER), which suits one instance. For more API
instances, set RUN_WORKERS=false and RUN_SCHEDULER=false on the API and run these processes instead.

Same start-up checks as the API: configuration profile, database role (pilot/production), schema at head, runtime
skills. It never migrates or seeds. SIGTERM/SIGINT stop it gracefully (WORKER_SHUTDOWN_GRACE_S). With --health-port it
answers GET /healthz on 127.0.0.1 (200 while its threads run, 503 otherwise) for a container health check.
"""
from __future__ import annotations

import argparse
import json
import logging
import signal
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

log = logging.getLogger("app.service")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.service")
    p.add_argument("mode", choices=["worker", "scheduler", "all"])
    p.add_argument("--health-port", type=int, default=0)
    args = p.parse_args(argv)

    from app.core.config import get_settings
    from app.core.logging import setup_logging
    from app.db import dispose_engine, engine
    from app.main import check_environment, load_agents
    from app.migrate import assert_at_head

    s = get_settings()
    setup_logging()
    check_environment()
    load_agents()
    assert_at_head(engine())
    pool = sched = None
    if args.mode in {"worker", "all"}:
        from app.platform.runtime import WorkerPool

        pool = WorkerPool(s.worker_count, s.worker_poll_s)
        pool.start()
    if args.mode in {"scheduler", "all"}:
        from app.platform.scheduler import Scheduler

        sched = Scheduler()
        sched.start()

    def healthy() -> tuple[bool, dict]:
        st = {"workers": f"{pool.alive()}/{pool.count}" if pool else "off", "scheduler": ("running" if sched.alive() else "stopped") if sched else "off"}
        return (not pool or pool.alive() == pool.count) and (not sched or sched.alive()), st

    server = None
    if args.health_port:
        class Health(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                ok, st = healthy()
                body = json.dumps({"status": "ok" if ok else "unhealthy", **st}).encode()
                self.send_response(200 if ok and self.path == "/healthz" else 503 if self.path == "/healthz" else 404)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):  # quiet
                pass

        server = ThreadingHTTPServer(("127.0.0.1", args.health_port), Health)
        threading.Thread(target=server.serve_forever, daemon=True, name="health").start()

    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    log.info("service %s started (workers=%s, scheduler=%s)", args.mode, pool.count if pool else 0, bool(sched))
    while not stop.wait(30):
        ok, st = healthy()
        if not ok:
            log.error("service %s unhealthy: %s", args.mode, st)
    log.info("service %s stopping: waiting up to %.0f s for tasks in progress", args.mode, s.worker_shutdown_grace_s)
    if sched:
        sched.stop()
    if pool:
        pool.stop(s.worker_shutdown_grace_s)
    if server:
        server.shutdown()
    dispose_engine()
    log.info("service %s stopped", args.mode)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
