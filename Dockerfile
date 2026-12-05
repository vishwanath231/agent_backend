# agent-backend: FastAPI API + in-process workers/scheduler (no UI; the console is the agent-frontend service).
# The same image also runs the one-shot migration (python -m app.migrate), a separate worker/scheduler process
# (python -m app.service worker|scheduler|all), the configuration check (python -m app.core.config check) and the
# operational tools in scripts/ (manage_users.py, db_backup.py). Runbook: docs/operations/deployment-runbook.md.
#
# Python 3.14 = the version the test suites run on. Dependencies are installed with constraints.txt (the exact versions of
# the tested environment), so a rebuild does not pick up untested releases.
# Base image pinned by digest (the one the 05-Dec-2026 rehearsal ran); bump deliberately for security patches, then re-run
# the regression and the rehearsal (docs/operations/deployment-runbook.md).
FROM python:3.14-slim@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    APP_ENV=production DATA_DIR=/data \
    # uvicorn trusts X-Forwarded-For only from these proxies (the console's nginx). Never "*" on a reachable port.
    FORWARDED_ALLOW_IPS=127.0.0.1
WORKDIR /app
COPY requirements.txt constraints.txt ./
RUN pip install -r requirements.txt -c constraints.txt
COPY alembic.ini pyproject.toml ./
COPY app ./app
COPY migrations ./migrations
COPY skills ./skills
COPY scripts ./scripts
RUN useradd --system --uid 10001 --home /app app && mkdir -p /data && chown -R app:app /data
USER app
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/readyz', timeout=4).status==200 else 1)"
# --timeout-graceful-shutdown: SIGTERM closes open connections (e.g. the notification stream) after 15 s, then the
# lifespan stops the scheduler and waits WORKER_SHUTDOWN_GRACE_S (20 s) for tasks in progress. Give the container at
# least 45 s to stop (compose stop_grace_period / Cloud Run allows 10 s by default: see the runbook).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--timeout-graceful-shutdown", "15", "--no-server-header"]
