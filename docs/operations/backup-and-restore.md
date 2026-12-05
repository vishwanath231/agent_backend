# Backup, restore and verification runbook

> **15-day production run (owner decision 06-Dec-2026): no backups.** That deployment has no Cloud SQL automated
> backups, no PITR, no final backup at deletion and no versioned copies of application files. The owner accepts the
> risk. This runbook and `scripts/db_backup.py` do not apply to it; see `production-deployment.md` §5. Business records
> that must be retained are exported separately by the owner before decommissioning.

Status: tool and procedure implemented and **drilled on 05-Dec-2026** in the isolated rehearsal stack. Results are in
`docs/implementation/production-hardening-report.md` §7. The application does not schedule backups itself; scheduling
belongs to the hosting platform (§5). This document supersedes the manual commands in `docs/database/backup-recovery.md`.

## 1. What is backed up

| Item | How | Tool |
|---|---|---|
| Application database: the nine schemas + `public.alembic_version` | logical dump (`pg_dump -Fc`) from **one exported snapshot**, with a manifest of the same snapshot | `scripts/db_backup.py backup` |
| Gateway schema `litellm` (keys, spend log) | separate dump as role `litellm_gateway` (`--schemas litellm`); keys can also be re-provisioned from keys.yaml | same tool |
| `DATA_DIR` files (attachments, generated PDFs, review evidence) | tar.gz with the SHA-256 of every file | `scripts/db_backup.py files` |
| Secrets | the secret store's own backup. Never in a dump or archive | n/a |

The manifest is `<dump>.manifest.json`. It records:
- source database, server version, Alembic revision;
- the row count of every table;
- the audit-chain head (id and hash);
- SHA-256 digests of approvals (id, status, action, artifact id/version/hash, stage, decisions, row_version), workflows,
  tasks and executions;
- every artifact's SHA-256;
- the dump file's own SHA-256.

## 2. Commands

Run them with the PostgreSQL 18 client tools (`--pg-bin`, or on PATH). Pass passwords in the URL or the environment,
never as separate command-line values. The tool puts them in `PGPASSWORD`.

```bash
# backup (read-only for the database; run as the schema owner agents_migrator)
python scripts/db_backup.py backup --url postgresql://agents_migrator:...@<host>:5432/manufacturing_agents --out <backup dir>
python scripts/db_backup.py files  --data-dir <DATA_DIR> --out <backup dir>          # in the API container: /data

# restore into a NEW, isolated database (refused if it exists, equals the source, or lacks "restore"/"drill" in its name)
python scripts/db_backup.py restore --dump <file>.dump --admin-url postgresql://<admin>:...@<host>:5432/postgres \
       --target manufacturing_agents_restore_<date>

# verify, as agents_app (this also checks least privilege) and against the files archive
python scripts/db_backup.py verify --url postgresql://agents_app:...@<host>:5432/manufacturing_agents_restore_<date> \
       --manifest <file>.manifest.json --files <data-dir archive>.tar.gz
python scripts/verify_database.py      # with DATABASE_URL = the restored database: 16 structural checks
```

**Restore details.** The restore creates the database owned by `agents_migrator` and restores as that role
(`--no-owner --role`). It then re-applies what initdb sets:
- database `CONNECT` grants for `agents_app` and `agents_readonly`;
- schema `public` owned by the migrator, with no `CREATE` for PUBLIC and `USAGE` for PUBLIC.

The roles are cluster-level and must exist on the target server. Create them with
`deploy/postgres/initdb/01-roles-and-databases.sh` or the steps in migration-guide.md.

**Verify checks**, all of which must pass:
- the revision;
- the exact row count of every table;
- the audit-chain head;
- the approval, workflow, task and execution digests;
- the runtime role's least privilege;
- full recomputation of the audit hash chain;
- every artifact file against its SHA-256.

## 3. Restoring service from a backup (incident)

1. Engage the emergency stop and stop the API and any worker process. The console may stay up.
2. Restore into a new database (§2), then run `verify` and `verify_database.py`. Both must pass.
3. Extract the `DATA_DIR` archive into the new volume or directory. `verify --files` must pass.
4. Point the API's `DATABASE_URL` at the restored database (secret store). Keep the old database untouched for analysis.
   Nothing here drops it.
5. Start the API. `/readyz` must be 200.
6. Run `python -m app.platform.ops check`.
7. Release the emergency stop with a reason.

What restarts correctly:
- **Approvals.** They are bound to content hashes; the digests prove they are unchanged.
- **Waiting workflows** resume.
- **Tasks that were `in_progress` at backup time.** JOB-12 re-queues them, and execution keys prevent duplicate sends.
- **Gateway calls in flight at backup time.** They have no app record. The gateway reconciliation lists them as orphaned
  (monitoring-and-alerts.md).

## 4. Before a migration or rollback

Always take a backup right before `python -m app.migrate`. For a revision that carries data, rollback means **restore the
pre-migration backup**, not `downgrade`. The drill showed why: downgrading `0017` dropped the model-call attribution ids
(34 of 34 rows lost their `step_id`) even though the schema round trip itself succeeded.

## 5. Schedule, retention and drills (proposed, owner to confirm: OQ-28 RPO/RTO/retention)

| Item | Proposal |
|---|---|
| Logical backup | daily, plus before every deployment or migration |
| Point-in-time recovery | managed service PITR or WAL archiving in production (RPO ≤ 15 min, if the owner confirms that target) |
| `DATA_DIR` | daily archive, or bucket versioning (gcp-infra stores `DATA_DIR` in Cloud Storage) |
| Retention | 30 daily backups, 12 monthly (proposal; OQ-28) |
| Restore drill | monthly into an isolated database, with `verify` and `verify_database.py`; record the output |
| Off-site copy | backups stored outside the database host or project |

The application never purges the audit log (`j_retention` removes only expired sessions and idempotency keys).
