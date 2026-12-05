# Backup and recovery

> **Superseded for operations (05-Dec-2026):** use `scripts/db_backup.py` and `docs/operations/backup-and-restore.md`
> (snapshot-consistent dump with a manifest, restore only into a new database, faithful-restore verification, drilled).
> The manual commands below remain valid background.

Status: the logical dump/restore below was executed on 03-Dec-2026 against the compose database. `verify_database.py`
on the restored copy passed 16/16, including privileges, triggers and the audit chain; the scratch copy was then
dropped. It has not been exercised on a production server, and the application schedules no backup job.

## What to back up

| Item | Where | How |
|---|---|---|
| Database `manufacturing_agents` | PostgreSQL (`pg-data` volume in compose) | `pg_dump` (logical) daily; WAL archiving / PITR for production |
| Files (attachments, generated PDFs) | `DATA_DIR` (`app-data` volume) | file-level copy, same schedule. `platform.artifacts.sha256` verifies restored files. |
| Secrets | `.env` / secret store | the secret store's own backup; never inside the database dump |

## Logical backup (development / small installations)

```bash
# custom format, includes schemas, data, triggers, grants; run as the owner or admin
docker compose exec -T db pg_dump -U agents_admin -d manufacturing_agents -Fc -f /tmp/ma.dump
docker compose cp db:/tmp/ma.dump ./backups/manufacturing_agents-$(date +%F).dump
```

## Restore into a new, empty database (never over the live one)

```bash
docker compose exec -T db createdb -U agents_admin -O agents_migrator manufacturing_agents_restore
docker compose cp ./backups/<file>.dump db:/tmp/restore.dump
docker compose exec -T db pg_restore -U agents_admin -d manufacturing_agents_restore --no-owner \
     --role=agents_migrator /tmp/restore.dump
# verify before switching DATABASE_URL to it:
DATABASE_URL=postgresql+psycopg://agents_app:...@127.0.0.1:5433/manufacturing_agents_restore \
     python scripts/verify_database.py          # revision, schemas, triggers, privileges, audit hash chain
```

The roles are cluster-level and not in a database dump. On a new server, create them first (init script or
migration-guide.md). `verify_database.py` includes the audit hash-chain check, so a restore that lost or reordered
audit rows fails it.

## Production recommendations (not implemented here)

- Continuous WAL archiving (e.g. pgBackRest or the managed service's PITR), RPO ≤ 15 min, plus a nightly logical
  dump kept off-site.
- Monthly restore drill into a scratch database, with `verify_database.py` and a row-count comparison.
- Retention: the audit log is never purged by the application (`j_retention` removes only expired sessions and
  idempotency keys). Any archival of old audit rows is a DBA procedure that preserves the hash chain.
- Before any `python -m app.migrate downgrade <rev> --confirm-data-loss` (refused without the flag), take a backup. Downgrades of the baseline revisions drop tables; 0017 drops the attribution ids. Prefer restoring the pre-migration backup.
