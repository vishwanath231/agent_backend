"""governance and audit schemas: policies, approvals, artifact snapshots, audit log

Revision ID: 0003_governance_audit
Revises: 0002_identity_platform
Generated from app.models (frozen here; later model changes need a new revision).
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0003_governance_audit"
down_revision = "0002_identity_platform"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ### generated from app.models ###
    op.create_table('audit_log',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('ts', sa.DateTime(timezone=True), nullable=False),
    sa.Column('actor', sa.String(length=40), nullable=False),
    sa.Column('actor_type', sa.String(length=10), nullable=False),
    sa.Column('action', sa.String(length=80), nullable=False),
    sa.Column('entity_type', sa.String(length=40), nullable=True),
    sa.Column('entity_id', sa.String(length=40), nullable=True),
    sa.Column('details', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('trace_id', sa.String(length=40), nullable=True),
    sa.Column('ip', sa.String(length=64), nullable=True),
    sa.Column('prev_hash', sa.String(length=64), nullable=False),
    sa.Column('hash', sa.String(length=64), nullable=False),
    sa.CheckConstraint("actor_type IN ('user', 'agent', 'system')", name=op.f('ck_audit_log_actor_type')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_audit_log')),
    schema='audit'
    )
    op.create_table('artifact_snapshots',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('artifact_type', sa.String(length=40), nullable=False),
    sa.Column('artifact_id', sa.String(length=40), nullable=False),
    sa.Column('artifact_version', sa.Integer(), nullable=False),
    sa.Column('content_hash', sa.String(length=64), nullable=False),
    sa.Column('payload', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=False),
    sa.Column('trace_id', sa.String(length=40), nullable=True),
    sa.CheckConstraint('artifact_version >= 1', name=op.f('ck_artifact_snapshots_version_positive')),
    sa.CheckConstraint('length(content_hash) = 64', name=op.f('ck_artifact_snapshots_hash_length')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_artifact_snapshots')),
    sa.UniqueConstraint('artifact_type', 'artifact_id', 'content_hash', name=op.f('uq_artifact_snapshots_artifact_type_artifact_id_content_hash')),
    schema='governance'
    )
    op.create_table('policies',
    sa.Column('key', sa.String(length=80), nullable=False),
    sa.Column('value', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.PrimaryKeyConstraint('key', name=op.f('pk_policies')),
    schema='governance'
    )
    op.create_table('approvals',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('action', sa.String(length=30), nullable=False),
    sa.Column('status', sa.String(length=30), nullable=False),
    sa.Column('band', sa.String(length=4), nullable=True),
    sa.Column('amount', sa.Numeric(), nullable=True),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('artifact_type', sa.String(length=40), nullable=False),
    sa.Column('artifact_id', sa.String(length=40), nullable=False),
    sa.Column('artifact_version', sa.Integer(), nullable=False),
    sa.Column('artifact_hash', sa.String(length=64), nullable=False),
    sa.Column('package', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('required_roles', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('stage', sa.Integer(), nullable=False),
    sa.Column('requested_by', sa.String(length=40), nullable=False),
    sa.Column('requested_for_user', sa.String(length=40), nullable=True),
    sa.Column('decisions', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('execution_status', sa.String(length=30), nullable=True),
    sa.Column('workflow_id', sa.String(length=40), nullable=True),
    sa.Column('related', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('trace_id', sa.String(length=40), nullable=True),
    sa.Column('snapshot_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.CheckConstraint("action IN ('AP-QUO-SEND', 'AP-DISC', 'AP-DEL-COMMIT', 'AP-RFQ-SEND', 'AP-SUP-SELECT', 'AP-PO-ISSUE', 'AP-FUP-SEND')", name=op.f('ck_approvals_action')),
    sa.CheckConstraint("band IS NULL OR band IN ('B1', 'B2', 'B3')", name=op.f('ck_approvals_band')),
    sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name=op.f('ck_approvals_currency_iso')),
    sa.CheckConstraint("status IN ('pending', 'approved', 'rejected', 'changes_requested', 'expired', 'cancelled')", name=op.f('ck_approvals_status')),
    sa.CheckConstraint('amount IS NULL OR amount >= 0', name=op.f('ck_approvals_amount_non_negative')),
    sa.CheckConstraint('length(artifact_hash) = 64', name=op.f('ck_approvals_hash_length')),
    sa.ForeignKeyConstraint(['snapshot_id'], ['governance.artifact_snapshots.id'], name=op.f('fk_approvals_snapshot_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_approvals')),
    schema='governance'
    )
    op.create_index(op.f('ix_audit_audit_log_entity_id'), 'audit_log', ['entity_id'], unique=False, schema='audit')
    op.create_index(op.f('ix_audit_audit_log_entity_type'), 'audit_log', ['entity_type', 'entity_id'], unique=False, schema='audit')
    op.create_index(op.f('ix_audit_audit_log_trace_id'), 'audit_log', ['trace_id'], unique=False, schema='audit')
    op.create_index(op.f('ix_audit_audit_log_ts'), 'audit_log', ['ts'], unique=False, schema='audit')
    op.create_index(op.f('ix_governance_artifact_snapshots_artifact_type'), 'artifact_snapshots', ['artifact_type', 'artifact_id', 'artifact_version'], unique=False, schema='governance')
    op.create_index(op.f('ix_governance_approvals_artifact_id'), 'approvals', ['artifact_id'], unique=False, schema='governance')
    op.create_index(op.f('ix_governance_approvals_status'), 'approvals', ['status', 'action'], unique=False, schema='governance')
    op.create_index(op.f('ix_governance_approvals_trace_id'), 'approvals', ['trace_id'], unique=False, schema='governance')
    # ### end Alembic commands ###


def downgrade() -> None:
    # ### generated from app.models ###
    op.drop_index(op.f('ix_governance_approvals_trace_id'), table_name='approvals', schema='governance')
    op.drop_index(op.f('ix_governance_approvals_status'), table_name='approvals', schema='governance')
    op.drop_index(op.f('ix_governance_approvals_artifact_id'), table_name='approvals', schema='governance')
    op.drop_index(op.f('ix_governance_artifact_snapshots_artifact_type'), table_name='artifact_snapshots', schema='governance')
    op.drop_index(op.f('ix_audit_audit_log_ts'), table_name='audit_log', schema='audit')
    op.drop_index(op.f('ix_audit_audit_log_trace_id'), table_name='audit_log', schema='audit')
    op.drop_index(op.f('ix_audit_audit_log_entity_type'), table_name='audit_log', schema='audit')
    op.drop_index(op.f('ix_audit_audit_log_entity_id'), table_name='audit_log', schema='audit')
    op.drop_table('approvals', schema='governance')
    op.drop_table('policies', schema='governance')
    op.drop_table('artifact_snapshots', schema='governance')
    op.drop_table('audit_log', schema='audit')
    # ### end Alembic commands ###
