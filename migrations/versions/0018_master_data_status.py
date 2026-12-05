"""Standalone master data management: active status and customer credit verification (owner authorisation 05-Dec-2026)

Additive only. ERP integration is not applicable; master data is maintained in the application (scripts and console
Master Data section). Business execution in pilot/production uses only active, application-maintained rows.

* master_data.{customers, customer_contacts, suppliers, supplier_items, purchase_history, stock_balances, price_list,
  fx_rates, bom_lines, routings}: + active boolean NOT NULL DEFAULT true (items already has it). Existing rows become
  active (the server default), which keeps every current behaviour.
* master_data.customers: + credit_verified_at timestamptz NULL, credit_verified_by varchar(64) NULL. Stamped when Finance
  maintains the credit information; standalone mode treats credit older than the policy limit as unverified.

Revision ID: 0018_master_data_status
Revises: 0017_agent_run_step_id
Create Date: 2026-12-05 20:00:00
"""
from alembic import op
import sqlalchemy as sa

revision = '0018_master_data_status'
down_revision = '0017_agent_run_step_id'
branch_labels = None
depends_on = None

TABLES = ("customers", "customer_contacts", "suppliers", "supplier_items", "purchase_history", "stock_balances",
          "price_list", "fx_rates", "bom_lines", "routings")


def upgrade() -> None:
    for t in TABLES:
        op.add_column(t, sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False), schema='master_data')
    op.add_column('customers', sa.Column('credit_verified_at', sa.DateTime(timezone=True), nullable=True), schema='master_data')
    op.add_column('customers', sa.Column('credit_verified_by', sa.String(length=64), nullable=True), schema='master_data')


def downgrade() -> None:
    # Drops the status and verification columns (their values are lost): restore the pre-migration backup instead
    # (docs/operations/backup-and-restore.md §4); `python -m app.migrate downgrade` refuses without --confirm-data-loss.
    op.drop_column('customers', 'credit_verified_by', schema='master_data')
    op.drop_column('customers', 'credit_verified_at', schema='master_data')
    for t in reversed(TABLES):
        op.drop_column(t, 'active', schema='master_data')
