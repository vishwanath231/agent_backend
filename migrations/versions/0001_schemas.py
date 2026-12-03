"""logical schemas of the manufacturing_agents database (ADR-014)

Revision ID: 0001_schemas
Revises:
Create Date: 2026-12-03

Baseline of the schema-per-domain layout. Supersedes the earlier public-schema revisions 0001/0002 (kept in git
history); app.migrate refuses databases stamped with those ids instead of altering them.
"""
from alembic import op

revision = "0001_schemas"
down_revision = None
branch_labels = None
depends_on = None

# frozen copy of app.db.SCHEMAS at this revision
SCHEMAS = ("identity", "master_data", "sales", "procurement", "governance", "agent_runtime", "integration", "platform",
           "audit")
COMMENTS = {
    "identity": "Users and sessions (projection of the identity provider, DP-04)",
    "master_data": "Read projections of ERP/CRM masters and AG-03 stub inventory records (Ch 16.2)",
    "sales": "AG-02 Sales & CRM records",
    "procurement": "AG-04 Procurement & Supplier records",
    "governance": "Approvals, immutable approved-artifact snapshots, versioned policies",
    "agent_runtime": "Tasks, workflows, model/tool/skill traces, agent and skill controls, job leases",
    "integration": "Mail, conversation threads, outbox events, idempotent external executions, API idempotency keys",
    "platform": "Notifications, document/artifact metadata, business-id sequences",
    "audit": "Append-only, hash-chained audit log",
}


def upgrade() -> None:
    for s in SCHEMAS:
        op.execute(f'CREATE SCHEMA IF NOT EXISTS "{s}"')
        op.execute(f"COMMENT ON SCHEMA \"{s}\" IS '{COMMENTS[s]}'")


def downgrade() -> None:
    for s in reversed(SCHEMAS):
        op.execute(f'DROP SCHEMA IF EXISTS "{s}" RESTRICT')  # RESTRICT: never cascades into data
