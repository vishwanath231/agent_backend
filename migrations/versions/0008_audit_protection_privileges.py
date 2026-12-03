"""append-only audit log, table comments and least-privilege grants for the runtime roles

Revision ID: 0008_audit_protection_privileges
Revises: 0007_procurement

* audit.audit_log: BEFORE UPDATE/DELETE trigger raises (also for the schema owner); TRUNCATE is not granted to any
  runtime role. The application role gets SELECT and INSERT only.
* governance.artifact_snapshots: immutable the same way (an approved version must stay reconstructable).
* agents_app: USAGE on the nine schemas, SELECT/INSERT/UPDATE/DELETE on business tables, sequences for serial ids,
  no CREATE anywhere. agents_readonly: SELECT only. Default privileges cover tables added by later revisions.
* Grants are applied only when the roles exist (they are created by deploy/postgres/initdb or by the DBA, see
  docs/database/database-security.md), so the revision also runs on a single-role development server.
"""
from alembic import op

revision = "0008_audit_protection_privileges"
down_revision = "0007_procurement"
branch_labels = None
depends_on = None

SCHEMAS = ("identity", "master_data", "sales", "procurement", "governance", "agent_runtime", "integration", "platform",
           "audit")
DML_SCHEMAS = tuple(s for s in SCHEMAS if s != "audit")
APP, RO = "agents_app", "agents_readonly"

IMMUTABLE_FN = """
CREATE OR REPLACE FUNCTION audit.reject_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '%.% is append-only: % is not allowed', TG_TABLE_SCHEMA, TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'insufficient_privilege';
END;
$$;
"""


def _if_role(role: str, sql: str) -> None:
    body = sql.replace("'", "''")
    op.execute(f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') THEN EXECUTE '{body}'; "
               f"END IF; END $$;")


def upgrade() -> None:
    op.execute(IMMUTABLE_FN)
    for table in ("audit.audit_log", "governance.artifact_snapshots"):
        name = table.split(".")[1]
        op.execute(f"CREATE TRIGGER trg_{name}_immutable BEFORE UPDATE OR DELETE ON {table} "
                   f"FOR EACH ROW EXECUTE FUNCTION audit.reject_mutation()")
    op.execute("COMMENT ON TABLE audit.audit_log IS 'Append-only, hash-chained (prev_hash -> hash). UPDATE/DELETE "
               "rejected by trigger; runtime role has SELECT, INSERT only.'")
    op.execute("COMMENT ON TABLE governance.artifact_snapshots IS 'Immutable copy of the exact artifact content an "
               "approval was requested for (content_hash = approvals.artifact_hash).'")

    for s in SCHEMAS:
        op.execute(f"REVOKE ALL ON SCHEMA {s} FROM PUBLIC")
        _if_role(APP, f"GRANT USAGE ON SCHEMA {s} TO {APP}")
        _if_role(RO, f"GRANT USAGE ON SCHEMA {s} TO {RO}")
        _if_role(RO, f"GRANT SELECT ON ALL TABLES IN SCHEMA {s} TO {RO}")
        _if_role(RO, f"ALTER DEFAULT PRIVILEGES IN SCHEMA {s} GRANT SELECT ON TABLES TO {RO}")
    for s in DML_SCHEMAS:
        _if_role(APP, f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {s} TO {APP}")
        _if_role(APP, f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA {s} TO {APP}")
        _if_role(APP, f"ALTER DEFAULT PRIVILEGES IN SCHEMA {s} GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {APP}")
        _if_role(APP, f"ALTER DEFAULT PRIVILEGES IN SCHEMA {s} GRANT USAGE, SELECT ON SEQUENCES TO {APP}")
    # snapshots: written once, never changed or removed by the application
    _if_role(APP, f"REVOKE UPDATE, DELETE ON governance.artifact_snapshots FROM {APP}")
    # audit: append + read only
    _if_role(APP, f"GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA audit TO {APP}")
    _if_role(APP, f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA audit TO {APP}")
    _if_role(APP, f"ALTER DEFAULT PRIVILEGES IN SCHEMA audit GRANT SELECT, INSERT ON TABLES TO {APP}")
    _if_role(APP, f"ALTER DEFAULT PRIVILEGES IN SCHEMA audit GRANT USAGE, SELECT ON SEQUENCES TO {APP}")
    # the runtime role may read the migration version (start-up head check) but not change it
    _if_role(APP, f"GRANT SELECT ON public.alembic_version TO {APP}")
    _if_role(RO, f"GRANT SELECT ON public.alembic_version TO {RO}")


def downgrade() -> None:
    for role in (APP, RO):
        for s in SCHEMAS:
            _if_role(role, f"ALTER DEFAULT PRIVILEGES IN SCHEMA {s} REVOKE ALL ON TABLES FROM {role}")
            _if_role(role, f"ALTER DEFAULT PRIVILEGES IN SCHEMA {s} REVOKE ALL ON SEQUENCES FROM {role}")
            _if_role(role, f"REVOKE ALL ON ALL TABLES IN SCHEMA {s} FROM {role}")
            _if_role(role, f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA {s} FROM {role}")
            _if_role(role, f"REVOKE ALL ON SCHEMA {s} FROM {role}")
        _if_role(role, f"REVOKE ALL ON public.alembic_version FROM {role}")
    op.execute("DROP TRIGGER IF EXISTS trg_artifact_snapshots_immutable ON governance.artifact_snapshots")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_log_immutable ON audit.audit_log")
    op.execute("DROP FUNCTION IF EXISTS audit.reject_mutation()")
