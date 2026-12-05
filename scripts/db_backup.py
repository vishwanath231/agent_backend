"""PostgreSQL backup, restore into an ISOLATED database, and verification (production readiness R-3; runbook:
docs/operations/backup-and-restore.md). Uses the PostgreSQL client tools (pg_dump / pg_restore of the server's major
version or newer): --pg-bin, else PATH.

  backup   python scripts/db_backup.py backup --url <owner URL> --out <dir>
           Logical dump (custom format) of the application schemas, taken from ONE exported snapshot together with a
           manifest of that snapshot: revision, row count of every table, audit chain head, and digests of approvals,
           workflows and tasks. Read-only for the database. The gateway's schema `litellm` belongs to the gateway role:
           back it up separately with that role (--schemas litellm) if its spend history must be kept.
  files    python scripts/db_backup.py files --data-dir <DATA_DIR> --out <dir>
           tar.gz of DATA_DIR (attachments, generated PDFs, evidence) with the SHA-256 of every file.
  restore  python scripts/db_backup.py restore --dump <file> --admin-url <URL with CREATEDB> --target <new name>
           Creates a NEW database (refused if it exists or matches the source name; names must contain "restore" or
           "drill"), restores as the schema owner, re-applies the database grants of initdb. Never touches another DB.
  verify   python scripts/db_backup.py verify --url <restored DB URL> --manifest <manifest.json> [--files <tar.gz>]
           Revision, exact row counts, audit hash chain, approval/workflow/task digests, least-privilege role check (when
           connected as agents_app), and every artifact's file against its SHA-256. Exit 0 = the restore is faithful.

Passwords are passed to the tools through PGPASSWORD (never on a command line) and are never printed.
"""
from __future__ import annotations

import _bootstrap  # noqa: F401

import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from urllib.parse import unquote, urlparse

from sqlalchemy import create_engine, pool, text

from app.db import SCHEMAS  # noqa: E402

APP_SCHEMAS = list(SCHEMAS)
DIGESTS = {
    "approvals": "SELECT id, status, action, artifact_id, artifact_version, artifact_hash, stage, decisions, row_version FROM governance.approvals ORDER BY id",
    "workflows": "SELECT id, definition, status, current_step, row_version FROM agent_runtime.workflows ORDER BY id",
    "tasks": "SELECT id, capability, status, attempts, row_version FROM agent_runtime.tasks ORDER BY id",
    "executions": "SELECT id, execution_key, status, approval_id FROM integration.executions ORDER BY id",
}


def _sa_url(url: str) -> str:
    return url if "+psycopg" in url else url.replace("postgresql://", "postgresql+psycopg://", 1)


def _libpq(url: str) -> tuple[list[str], dict]:
    """(connection arguments, environment) for the PostgreSQL tools, password in PGPASSWORD only."""
    u = urlparse(url.replace("+psycopg", ""))
    env = {**os.environ, "PGPASSWORD": unquote(u.password or "")}
    args = ["-h", u.hostname or "127.0.0.1", "-p", str(u.port or 5432), "-U", unquote(u.username or "")]
    return args, env


def _dbname(url: str) -> str:
    return urlparse(url).path.lstrip("/").split("?")[0]


def _tool(name: str, pg_bin: str | None) -> str:
    for cand in ([str(Path(pg_bin) / name)] if pg_bin else []) + [name]:
        found = shutil.which(cand) or shutil.which(cand + ".exe")
        if found:
            return found
    raise SystemExit(f"{name} not found: pass --pg-bin <PostgreSQL bin directory> (same major version as the server or newer)")


def _tables(c) -> list[str]:
    return [f"{s}.{t}" for s, t in c.execute(text(
        "SELECT schemaname, tablename FROM pg_tables WHERE schemaname = ANY(:s) ORDER BY 1, 2"), {"s": APP_SCHEMAS})]


def state(c) -> dict:
    """The facts a faithful restore must reproduce, read in the caller's transaction (snapshot)."""
    from app.migrate import current_revision

    counts = {t: c.execute(text(f"SELECT count(*) FROM {t}")).scalar() for t in _tables(c)}
    head = c.execute(text("SELECT id, hash FROM audit.audit_log ORDER BY id DESC LIMIT 1")).first()
    digests = {}
    for name, sql in DIGESTS.items():
        h = hashlib.sha256()
        for row in c.execute(text(sql)):
            h.update(json.dumps([str(v) for v in row]).encode())
        digests[name] = h.hexdigest()
    arts = [{"id": i, "sha256": s} for i, s in c.execute(text("SELECT id, sha256 FROM platform.artifacts ORDER BY id"))]
    return {"revision": current_revision(c), "row_counts": counts, "audit_head": {"id": head[0], "hash": head[1]} if head else None,
            "digests": digests, "artifacts": arts}


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def cmd_backup(a) -> int:
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    schemas = a.schemas.split(",") if a.schemas else APP_SCHEMAS + ["public"]
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    src = _dbname(a.url)
    dump = out / f"{src}-{stamp}.dump"
    eng = create_engine(_sa_url(a.url), poolclass=pool.NullPool)
    with eng.connect() as c:
        c.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        snap = c.execute(text("SELECT pg_export_snapshot()")).scalar()
        manifest = {"source_database": src, "taken_at": stamp, "server_version": c.execute(text("SHOW server_version")).scalar(),
                    "schemas": schemas, **(state(c) if "audit" in schemas else {})}
        args, env = _libpq(a.url)
        cmd = [_tool("pg_dump", a.pg_bin), *args, "-d", src, "-Fc", "--snapshot", snap, "-f", str(dump)]
        for s in schemas:
            cmd += ["-n", s]
        r = subprocess.run(cmd, env=env, capture_output=True, text=True)
        c.rollback()
    if r.returncode != 0:
        raise SystemExit(f"pg_dump failed: {r.stderr.strip()[:2000]}")
    manifest["dump_file"] = dump.name
    manifest["dump_sha256"] = _sha256_file(dump)
    manifest["dump_bytes"] = dump.stat().st_size
    (out / f"{dump.stem}.manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"backup: {dump} ({manifest['dump_bytes']} bytes, sha256 {manifest['dump_sha256'][:16]}...)")
    print(f"manifest: {out / (dump.stem + '.manifest.json')} - revision {manifest.get('revision')}, "
          f"{sum(manifest.get('row_counts', {}).values())} rows in {len(manifest.get('row_counts', {}))} tables")
    return 0


def cmd_files(a) -> int:
    root, out = Path(a.data_dir), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    arc = out / f"data-dir-{stamp}.tar.gz"
    files = {}
    with tarfile.open(arc, "w:gz") as tar:
        for p in sorted(root.rglob("*")):
            if p.is_file():
                rel = p.relative_to(root).as_posix()
                files[rel] = _sha256_file(p)
                tar.add(p, arcname=rel)
    (out / f"{arc.name}.manifest.json").write_text(json.dumps({"taken_at": stamp, "files": files}, indent=2), encoding="utf-8")
    print(f"files: {arc} ({len(files)} file(s))")
    return 0


def cmd_restore(a) -> int:
    target = a.target
    manifest = json.loads(Path(a.dump).with_suffix(".manifest.json").read_text(encoding="utf-8")) if a.dump.endswith(".dump") else {}
    if not ("restore" in target or "drill" in target) or not target.replace("_", "").isalnum():
        raise SystemExit("refused: the target name must contain 'restore' or 'drill' and only letters, digits and _")
    if target == manifest.get("source_database") or target == _dbname(a.admin_url):
        raise SystemExit("refused: never restore over the source or the connected database")
    if manifest.get("dump_sha256") and manifest["dump_sha256"] != _sha256_file(Path(a.dump)):
        raise SystemExit("refused: the dump file does not match its manifest checksum")
    eng = create_engine(_sa_url(a.admin_url), poolclass=pool.NullPool, isolation_level="AUTOCOMMIT")
    with eng.connect() as c:
        if c.execute(text("SELECT 1 FROM pg_database WHERE datname = :d"), {"d": target}).first():
            raise SystemExit(f"refused: database {target} already exists (restore only into a new database)")
        c.execute(text(f'CREATE DATABASE "{target}" OWNER {a.owner} ENCODING \'UTF8\''))
        c.execute(text(f'REVOKE ALL ON DATABASE "{target}" FROM PUBLIC'))
        c.execute(text(f'GRANT CONNECT, TEMPORARY ON DATABASE "{target}" TO agents_app'))
        c.execute(text(f'GRANT CONNECT ON DATABASE "{target}" TO agents_readonly'))
    teng = create_engine(_sa_url(a.admin_url).rsplit("/", 1)[0] + f"/{target}", poolclass=pool.NullPool, isolation_level="AUTOCOMMIT")
    with teng.connect() as c:
        # the dump carries schema public (alembic_version); the brand-new database's own empty public schema makes way
        c.execute(text("DROP SCHEMA public"))
    args, env = _libpq(a.admin_url)
    r = subprocess.run([_tool("pg_restore", a.pg_bin), *args, "-d", target, "--no-owner", f"--role={a.owner}", "--exit-on-error",
                        a.dump], env=env, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"pg_restore failed: {r.stderr.strip()[:2000]}")
    with teng.connect() as c:  # as initdb: only the owner creates in public; everyone may use it (alembic_version is read by agents_app)
        c.execute(text(f"ALTER SCHEMA public OWNER TO {a.owner}"))
        c.execute(text("REVOKE CREATE ON SCHEMA public FROM PUBLIC"))
        c.execute(text("GRANT USAGE ON SCHEMA public TO PUBLIC"))
    teng.dispose()
    print(f"restore: {a.dump} -> new database {target} (owner {a.owner}); now run verify against it")
    return 0


def cmd_verify(a) -> int:
    from sqlalchemy.orm import Session

    from app.platform import audit, ops

    m = json.loads(Path(a.manifest).read_text(encoding="utf-8"))
    results: list[tuple[str, bool, str]] = []
    eng = create_engine(_sa_url(a.url), poolclass=pool.NullPool)
    with eng.connect() as c:
        got = state(c)
        results.append(("revision", got["revision"] == m["revision"], f"{got['revision']} (backup {m['revision']})"))
        diff = {t: (m["row_counts"].get(t), n) for t, n in got["row_counts"].items() if m["row_counts"].get(t) != n}
        missing = sorted(set(m["row_counts"]) - set(got["row_counts"]))
        results.append(("row counts", not diff and not missing,
                        f"{len(got['row_counts'])} tables, {sum(got['row_counts'].values())} rows" + (f"; diff {diff} missing {missing}" if diff or missing else "")))
        results.append(("audit chain head", got["audit_head"] == m["audit_head"], f"{got['audit_head'] and got['audit_head']['id']}"))
        for name in DIGESTS:
            results.append((f"{name} digest", got["digests"][name] == m["digests"][name], got["digests"][name][:16]))
        user = c.execute(text("SELECT current_user")).scalar()
        if user == "agents_app":
            probs = ops.db_role_problems(c)
            results.append(("runtime role privileges", not probs, "; ".join(probs) or "DML only, append-only audit"))
        c.rollback()
    with Session(eng) as db:
        ok, bad = audit.verify_chain(db)
        results.append(("audit hash chain", ok, "intact" if ok else f"broken at {bad}"))
    if a.files:
        with tarfile.open(a.files, "r:gz") as tar:
            names = {n.name: n for n in tar.getmembers() if n.isfile()}
            bad_files = []
            for art in got["artifacts"]:
                rel = f"artifacts/{art['sha256'][:2]}/{art['sha256']}"
                member = names.get(rel)
                data = tar.extractfile(member).read() if member else None
                if data is None or hashlib.sha256(data).hexdigest() != art["sha256"]:
                    bad_files.append(art["id"])
        results.append(("artifact files (sha256)", not bad_files, f"{len(got['artifacts'])} artifact(s)" + (f"; bad {bad_files}" if bad_files else "")))
    width = max(len(n) for n, _, _ in results)
    for n, ok, d in results:
        print(f"{'PASS' if ok else 'FAIL'}  {n:<{width}}  {d}")
    passed = all(ok for _, ok, _ in results)
    print(f"\nverify: {'FAITHFUL' if passed else 'NOT FAITHFUL'} ({sum(ok for _, ok, _ in results)}/{len(results)} checks)")
    if a.json:
        Path(a.json).write_text(json.dumps([{"check": n, "pass": ok, "detail": d} for n, ok, d in results], indent=2), encoding="utf-8")
    return 0 if passed else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backup")
    b.add_argument("--url", required=True)
    b.add_argument("--out", required=True)
    b.add_argument("--schemas", help="comma-separated (default: the application schemas + public)")
    b.add_argument("--pg-bin")
    b.set_defaults(fn=cmd_backup)
    f = sub.add_parser("files")
    f.add_argument("--data-dir", required=True)
    f.add_argument("--out", required=True)
    f.set_defaults(fn=cmd_files)
    r = sub.add_parser("restore")
    r.add_argument("--dump", required=True)
    r.add_argument("--admin-url", required=True)
    r.add_argument("--target", required=True)
    r.add_argument("--owner", default="agents_migrator")
    r.add_argument("--pg-bin")
    r.set_defaults(fn=cmd_restore)
    v = sub.add_parser("verify")
    v.add_argument("--url", required=True)
    v.add_argument("--manifest", required=True)
    v.add_argument("--files")
    v.add_argument("--json")
    v.set_defaults(fn=cmd_verify)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
