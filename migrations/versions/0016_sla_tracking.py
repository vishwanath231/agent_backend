"""SLA tracking columns (Stage 2, review M-01)

Additive only. P-01 §5.1 lists ``sla_due_at`` on every task; P-07 §2 lists it on every workflow; P-02 §5 "Notify
owner when sla_due_at is missed"; WF-01 §2.4 gives the default segment SLAs; P-05 §6 "SLA clock visible. Escalation
banner if overdue" for approvals.

* agent_runtime.tasks, agent_runtime.workflows, governance.approvals: + sla_due_at, sla_breached_at (timestamptz,
  nullable). Existing rows stay NULL (no SLA was ever recorded for them; nothing is back-dated).
* One partial index per table on the open, not yet breached deadlines (the JOB-05 watcher's scan).

Revision ID: 0016_sla_tracking
Revises: 0015_policy_versions
Create Date: 2026-12-04 14:00:00
"""
from alembic import op
import sqlalchemy as sa

revision = '0016_sla_tracking'
down_revision = '0015_policy_versions'
branch_labels = None
depends_on = None

TABLES = (("tasks", "agent_runtime", "sla_due_at IS NOT NULL AND sla_breached_at IS NULL"),
          ("workflows", "agent_runtime", "sla_due_at IS NOT NULL AND sla_breached_at IS NULL"),
          ("approvals", "governance", "status = 'pending' AND sla_due_at IS NOT NULL AND sla_breached_at IS NULL"))


def upgrade() -> None:
    for table, schema, where in TABLES:
        op.add_column(table, sa.Column('sla_due_at', sa.DateTime(timezone=True), nullable=True), schema=schema)
        op.add_column(table, sa.Column('sla_breached_at', sa.DateTime(timezone=True), nullable=True), schema=schema)
        op.create_index(f'ix_{table}_sla_open', table, ['sla_due_at'], unique=False, schema=schema,
                        postgresql_where=sa.text(where))


def downgrade() -> None:
    for table, schema, _ in reversed(TABLES):
        op.drop_index(f'ix_{table}_sla_open', table_name=table, schema=schema)
        op.drop_column(table, 'sla_breached_at', schema=schema)
        op.drop_column(table, 'sla_due_at', schema=schema)
