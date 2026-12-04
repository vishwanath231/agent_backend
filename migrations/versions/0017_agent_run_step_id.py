"""agent_runs.step_id for per-call model attribution (MA-1, approved 04-Dec-2026)

Additive only. docs/architecture/model-call-attribution-design.md Option A: every gateway call of a model step carries
the request tag ``step:<step_id>``; this column holds the same id on the step's agent_runs row, so the gateway spend log
joins the app ledger exactly (tool rounds, retries, fallback/escalation steps, orphaned calls).

* agent_runtime.agent_runs: + step_id varchar(36) NULL, indexed. Existing rows stay NULL (nothing is back-filled:
  their calls were never tagged). correlation_id keeps its meaning.

Revision ID: 0017_agent_run_step_id
Revises: 0016_sla_tracking
Create Date: 2026-12-04 22:00:00
"""
from alembic import op
import sqlalchemy as sa

revision = '0017_agent_run_step_id'
down_revision = '0016_sla_tracking'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('agent_runs', sa.Column('step_id', sa.String(length=36), nullable=True), schema='agent_runtime')
    op.create_index(op.f('ix_agent_runtime_agent_runs_step_id'), 'agent_runs', ['step_id'], unique=False, schema='agent_runtime')


def downgrade() -> None:
    op.drop_index(op.f('ix_agent_runtime_agent_runs_step_id'), table_name='agent_runs', schema='agent_runtime')
    op.drop_column('agent_runs', 'step_id', schema='agent_runtime')
