"""supplier follow-up uniqueness per business reference (Stage 1 verification 2.3)

Additive only: two partial unique indexes on procurement.supplier_followups. At most one ACTIVE (not sent, not
cancelled) reminder per (rfq_id, supplier_id) and one active delay follow-up per delay_id. A supplier with several
RFQs or delayed POs still gets one per transaction. Existing rows cannot conflict: the application already allowed only
one active row per reference.

Revision ID: 0014_sfu_open_uniqueness
Revises: 0013_supplier_followups
Create Date: 2026-12-04 08:00:00
"""
from alembic import op
import sqlalchemy as sa

revision = '0014_sfu_open_uniqueness'
down_revision = '0013_supplier_followups'
branch_labels = None
depends_on = None

ACTIVE = "'drafted', 'pending_approval', 'approved', 'changes_requested', 'rejected', 'failed'"


def upgrade() -> None:
    op.create_index('uq_supplier_followups_open_reminder', 'supplier_followups', ['rfq_id', 'supplier_id'], unique=True,
                    schema='procurement', postgresql_where=sa.text(f"kind = 'rfq_reminder' AND status IN ({ACTIVE})"))
    op.create_index('uq_supplier_followups_open_delay', 'supplier_followups', ['delay_id'], unique=True,
                    schema='procurement', postgresql_where=sa.text(f"kind = 'delay_followup' AND status IN ({ACTIVE})"))


def downgrade() -> None:
    op.drop_index('uq_supplier_followups_open_delay', table_name='supplier_followups', schema='procurement')
    op.drop_index('uq_supplier_followups_open_reminder', table_name='supplier_followups', schema='procurement')
