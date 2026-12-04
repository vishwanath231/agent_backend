"""supplier follow-ups (S-3, review findings F-02 / M-02 / M-03): procurement.supplier_followups

New table only (additive). Supplier RFQ reminders (PR-BR-07) and WF-04 delay follow-ups as approval-bound,
versioned messages sent through the execution service. Every FK is indexed; grants come from the default
privileges set in 0008. The governance.approvals action CHECK gains 'AP-SUP-FUP-SEND'. Downgrade drops only this
new table and restores the old CHECK (it refuses, rather than deleting, if AP-SUP-FUP-SEND approvals exist).

Revision ID: 0013_supplier_followups
Revises: 0012_followup_authorization
Create Date: 2026-12-04 01:48:39.505970
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0013_supplier_followups'
down_revision = '0012_followup_authorization'
branch_labels = None
depends_on = None

ACTIONS_OLD = "action IN ('AP-QUO-SEND', 'AP-DISC', 'AP-DEL-COMMIT', 'AP-RFQ-SEND', 'AP-SUP-SELECT', 'AP-PO-ISSUE', 'AP-FUP-SEND')"
ACTIONS_NEW = "action IN ('AP-QUO-SEND', 'AP-DISC', 'AP-DEL-COMMIT', 'AP-RFQ-SEND', 'AP-SUP-SELECT', 'AP-PO-ISSUE', 'AP-FUP-SEND', 'AP-SUP-FUP-SEND')"


def upgrade() -> None:
    op.drop_constraint(op.f('ck_approvals_action'), 'approvals', type_='check', schema='governance')
    op.create_check_constraint(op.f('ck_approvals_action'), 'approvals', ACTIONS_NEW, schema='governance')
    op.create_table('supplier_followups',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('supplier_id', sa.String(length=40), nullable=False),
    sa.Column('rfq_id', sa.String(length=40), nullable=True),
    sa.Column('po_id', sa.String(length=40), nullable=True),
    sa.Column('delay_id', sa.String(length=40), nullable=True),
    sa.Column('sequence', sa.Integer(), nullable=False),
    sa.Column('subject', sa.String(length=500), nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('attachments', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('thread_id', sa.String(length=40), nullable=True),
    sa.Column('in_reply_to', sa.String(length=250), nullable=True),
    sa.Column('content_version', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('approval_id', sa.String(length=40), nullable=True),
    sa.Column('execution_id', sa.String(length=40), nullable=True),
    sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('dedupe_key', sa.String(length=200), nullable=False),
    sa.Column('trace_id', sa.String(length=40), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.CheckConstraint("(kind = 'rfq_reminder' AND rfq_id IS NOT NULL) OR (kind = 'delay_followup' AND po_id IS NOT NULL AND delay_id IS NOT NULL)", name=op.f('ck_supplier_followups_target_present')),
    sa.CheckConstraint("kind IN ('rfq_reminder', 'delay_followup')", name=op.f('ck_supplier_followups_kind_valid')),
    sa.CheckConstraint("status <> 'sent' OR (execution_id IS NOT NULL AND sent_at IS NOT NULL)", name=op.f('ck_supplier_followups_sent_has_execution')),
    sa.CheckConstraint("status IN ('drafted', 'pending_approval', 'approved', 'changes_requested', 'rejected', 'sent', 'failed', 'cancelled')", name=op.f('ck_supplier_followups_status_valid')),
    sa.CheckConstraint('content_version >= 1', name=op.f('ck_supplier_followups_content_version_positive')),
    sa.CheckConstraint('sequence >= 1', name=op.f('ck_supplier_followups_sequence_positive')),
    sa.ForeignKeyConstraint(['approval_id'], ['governance.approvals.id'], name=op.f('fk_supplier_followups_approval_id')),
    sa.ForeignKeyConstraint(['delay_id'], ['procurement.delay_records.id'], name=op.f('fk_supplier_followups_delay_id')),
    sa.ForeignKeyConstraint(['execution_id'], ['integration.executions.id'], name=op.f('fk_supplier_followups_execution_id')),
    sa.ForeignKeyConstraint(['po_id'], ['procurement.purchase_orders.id'], name=op.f('fk_supplier_followups_po_id')),
    sa.ForeignKeyConstraint(['rfq_id'], ['procurement.rfqs.id'], name=op.f('fk_supplier_followups_rfq_id')),
    sa.ForeignKeyConstraint(['supplier_id'], ['master_data.suppliers.id'], name=op.f('fk_supplier_followups_supplier_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_supplier_followups')),
    sa.UniqueConstraint('dedupe_key', name=op.f('uq_supplier_followups_dedupe_key')),
    schema='procurement'
    )
    op.create_index(op.f('ix_procurement_supplier_followups_approval_id'), 'supplier_followups', ['approval_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_supplier_followups_delay_id'), 'supplier_followups', ['delay_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_supplier_followups_execution_id'), 'supplier_followups', ['execution_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_supplier_followups_po_id'), 'supplier_followups', ['po_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_supplier_followups_rfq_id'), 'supplier_followups', ['rfq_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_supplier_followups_status'), 'supplier_followups', ['status'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_supplier_followups_supplier_id'), 'supplier_followups', ['supplier_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_supplier_followups_trace_id'), 'supplier_followups', ['trace_id'], unique=False, schema='procurement')


def downgrade() -> None:
    op.drop_index(op.f('ix_procurement_supplier_followups_trace_id'), table_name='supplier_followups', schema='procurement')
    op.drop_index(op.f('ix_procurement_supplier_followups_supplier_id'), table_name='supplier_followups', schema='procurement')
    op.drop_index(op.f('ix_procurement_supplier_followups_status'), table_name='supplier_followups', schema='procurement')
    op.drop_index(op.f('ix_procurement_supplier_followups_rfq_id'), table_name='supplier_followups', schema='procurement')
    op.drop_index(op.f('ix_procurement_supplier_followups_po_id'), table_name='supplier_followups', schema='procurement')
    op.drop_index(op.f('ix_procurement_supplier_followups_execution_id'), table_name='supplier_followups', schema='procurement')
    op.drop_index(op.f('ix_procurement_supplier_followups_delay_id'), table_name='supplier_followups', schema='procurement')
    op.drop_index(op.f('ix_procurement_supplier_followups_approval_id'), table_name='supplier_followups', schema='procurement')
    op.drop_table('supplier_followups', schema='procurement')
    op.drop_constraint(op.f('ck_approvals_action'), 'approvals', type_='check', schema='governance')
    op.create_check_constraint(op.f('ck_approvals_action'), 'approvals', ACTIONS_OLD, schema='governance')
