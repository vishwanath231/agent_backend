"""customer follow-up authorisation (S-2, review finding F-01): content version on sales.followups

Additive only: a NOT NULL integer with server default 1, so existing rows become version 1. No data is changed or removed.

Revision ID: 0012_followup_authorization
Revises: 0011_mail_connections
Create Date: 2026-12-04 10:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0012_followup_authorization'
down_revision = '0011_mail_connections'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('followups', sa.Column('content_version', sa.Integer(), server_default='1', nullable=False), schema='sales')
    op.create_check_constraint(op.f('ck_followups_content_version_positive'), 'followups', 'content_version >= 1',
                               schema='sales')


def downgrade() -> None:
    op.drop_constraint(op.f('ck_followups_content_version_positive'), 'followups', type_='check', schema='sales')
    op.drop_column('followups', 'content_version', schema='sales')
