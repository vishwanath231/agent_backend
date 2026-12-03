#!/bin/sh
# Runs ONCE, when the PostgreSQL data volume is first initialised (docker-entrypoint-initdb.d). It never runs again
# for an existing volume - see docs/database/migration-guide.md for adding the roles to an existing server by hand.
#
# Identities (ADR-014, docs/database/database-security.md):
#   POSTGRES_USER     admin/superuser - server administration only; the application never uses it
#   agents_migrator   owns both databases and every schema/table; runs Alembic; not a superuser
#   agents_app        runtime role: DML on business tables, SELECT/INSERT only on audit.audit_log, no DDL
#   agents_readonly   SELECT only (reporting, support, auditors)
# Grants on tables are applied by the Alembic revision that creates them (they need the tables to exist).
set -eu
: "${DB_MIGRATOR_PASSWORD:?set DB_MIGRATOR_PASSWORD}"
: "${DB_APP_PASSWORD:?set DB_APP_PASSWORD}"
: "${DB_READONLY_PASSWORD:?set DB_READONLY_PASSWORD}"
APP_DB="${APP_DB_NAME:-manufacturing_agents}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v mig_pw="$DB_MIGRATOR_PASSWORD" -v app_pw="$DB_APP_PASSWORD" -v ro_pw="$DB_READONLY_PASSWORD" \
  -v app_db="$APP_DB" -v test_db="${APP_DB}_test" <<'SQL'
CREATE ROLE agents_app LOGIN PASSWORD :'app_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT CONNECTION LIMIT 60;
CREATE ROLE agents_readonly LOGIN PASSWORD :'ro_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT CONNECTION LIMIT 10;
CREATE ROLE agents_migrator LOGIN PASSWORD :'mig_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE CONNECTION LIMIT 10;
-- the migrator may SET ROLE to check what the runtime roles can do (tests); it gains no extra rights from this
GRANT agents_app, agents_readonly TO agents_migrator;
CREATE DATABASE :"app_db" OWNER agents_migrator ENCODING 'UTF8';
CREATE DATABASE :"test_db" OWNER agents_migrator ENCODING 'UTF8';
REVOKE ALL ON DATABASE :"app_db" FROM PUBLIC;
REVOKE ALL ON DATABASE :"test_db" FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE :"app_db" TO agents_app;
GRANT CONNECT ON DATABASE :"app_db" TO agents_readonly;
GRANT CONNECT, TEMPORARY ON DATABASE :"test_db" TO agents_app;
GRANT CONNECT ON DATABASE :"test_db" TO agents_readonly;
SQL

for db in "$APP_DB" "${APP_DB}_test"; do
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$db" <<'SQL'
-- nobody but the owner creates objects in public (only alembic_version lives there)
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO agents_migrator;
SQL
done
