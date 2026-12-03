"""identity and platform schemas: users, sessions, sequences, artifacts, notifications

Revision ID: 0002_identity_platform
Revises: 0001_schemas
Generated from app.models (frozen here; later model changes need a new revision).
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0002_identity_platform"
down_revision = "0001_schemas"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ### generated from app.models ###
    op.create_table('users',
    sa.Column('id', sa.String(length=32), nullable=False),
    sa.Column('email', sa.String(length=200), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('roles', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('password_hash', sa.String(length=300), nullable=False),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.Column('failed_logins', sa.Integer(), nullable=False),
    sa.Column('locked_until', sa.DateTime(timezone=True), nullable=True),
    sa.Column('delegate_to', sa.String(length=32), nullable=True),
    sa.Column('delegate_until', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_users')),
    sa.UniqueConstraint('email', name=op.f('uq_users_email')),
    schema='identity'
    )
    op.create_table('artifacts',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('kind', sa.String(length=40), nullable=False),
    sa.Column('filename', sa.String(length=250), nullable=False),
    sa.Column('content_type', sa.String(length=100), nullable=False),
    sa.Column('sha256', sa.String(length=64), nullable=False),
    sa.Column('size', sa.Integer(), nullable=False),
    sa.Column('storage_path', sa.String(length=400), nullable=False),
    sa.Column('entity_type', sa.String(length=40), nullable=True),
    sa.Column('entity_id', sa.String(length=40), nullable=True),
    sa.Column('party_id', sa.String(length=40), nullable=True),
    sa.Column('classification', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.CheckConstraint('length(sha256) = 64', name=op.f('ck_artifacts_sha256_length')),
    sa.CheckConstraint('size >= 0', name=op.f('ck_artifacts_size_non_negative')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_artifacts')),
    schema='platform'
    )
    op.create_table('notifications',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('user_id', sa.String(length=40), nullable=True),
    sa.Column('role', sa.String(length=40), nullable=True),
    sa.Column('kind', sa.String(length=40), nullable=False),
    sa.Column('title', sa.String(length=300), nullable=False),
    sa.Column('body', sa.Text(), nullable=True),
    sa.Column('link', sa.String(length=300), nullable=True),
    sa.Column('dedupe_key', sa.String(length=250), nullable=True),
    sa.Column('read', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_notifications')),
    sa.UniqueConstraint('dedupe_key', name=op.f('uq_notifications_dedupe_key')),
    schema='platform'
    )
    op.create_table('sequences',
    sa.Column('prefix', sa.String(length=10), nullable=False),
    sa.Column('year', sa.Integer(), nullable=False),
    sa.Column('value', sa.Integer(), nullable=False),
    sa.PrimaryKeyConstraint('prefix', 'year', name=op.f('pk_sequences')),
    schema='platform'
    )
    op.create_table('user_sessions',
    sa.Column('id', sa.String(length=80), nullable=False),
    sa.Column('user_id', sa.String(length=32), nullable=False),
    sa.Column('csrf_token', sa.String(length=80), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('ip', sa.String(length=64), nullable=True),
    sa.Column('revoked', sa.Boolean(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['identity.users.id'], name=op.f('fk_user_sessions_user_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_user_sessions')),
    schema='identity'
    )
    op.create_index(op.f('ix_platform_artifacts_entity_id'), 'artifacts', ['entity_id'], unique=False, schema='platform')
    op.create_index(op.f('ix_platform_artifacts_sha256'), 'artifacts', ['sha256'], unique=False, schema='platform')
    op.create_index('ix_notifications_unread', 'notifications', ['role', 'user_id'], unique=False, schema='platform', postgresql_where=sa.text('read = false'))
    op.create_index(op.f('ix_platform_notifications_role'), 'notifications', ['role'], unique=False, schema='platform')
    op.create_index(op.f('ix_platform_notifications_user_id'), 'notifications', ['user_id'], unique=False, schema='platform')
    # ### end Alembic commands ###


def downgrade() -> None:
    # ### generated from app.models ###
    op.drop_index(op.f('ix_platform_notifications_user_id'), table_name='notifications', schema='platform')
    op.drop_index(op.f('ix_platform_notifications_role'), table_name='notifications', schema='platform')
    op.drop_index('ix_notifications_unread', table_name='notifications', schema='platform', postgresql_where=sa.text('read = false'))
    op.drop_index(op.f('ix_platform_artifacts_sha256'), table_name='artifacts', schema='platform')
    op.drop_index(op.f('ix_platform_artifacts_entity_id'), table_name='artifacts', schema='platform')
    op.drop_table('user_sessions', schema='identity')
    op.drop_table('sequences', schema='platform')
    op.drop_table('notifications', schema='platform')
    op.drop_table('artifacts', schema='platform')
    op.drop_table('users', schema='identity')
    # ### end Alembic commands ###
