"""sales schema: AG-02 enquiries, opportunities, quotations, follow-ups

Revision ID: 0006_sales
Revises: 0005_master_data
Generated from app.models (frozen here; later model changes need a new revision).
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0006_sales"
down_revision = "0005_master_data"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ### generated from app.models ###
    op.create_table('enquiries',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('status', sa.String(length=30), nullable=False),
    sa.Column('customer_id', sa.String(length=40), nullable=True),
    sa.Column('customer_text', sa.String(length=300), nullable=True),
    sa.Column('contact_name', sa.String(length=200), nullable=True),
    sa.Column('contact_email', sa.String(length=200), nullable=True),
    sa.Column('owner_user_id', sa.String(length=32), nullable=True),
    sa.Column('source_message_id', sa.String(length=40), nullable=True),
    sa.Column('thread_id', sa.String(length=40), nullable=True),
    sa.Column('delivery_place', sa.String(length=200), nullable=True),
    sa.Column('incoterms', sa.String(length=20), nullable=True),
    sa.Column('need_by', sa.Date(), nullable=True),
    sa.Column('quote_by', sa.Date(), nullable=True),
    sa.Column('repeat_flag', sa.Boolean(), nullable=False),
    sa.Column('missing_fields', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('conflicts', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('confidence', sa.Numeric(), nullable=True),
    sa.Column('sources', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('extraction', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('match_method', sa.String(length=30), nullable=True),
    sa.Column('workflow_id', sa.String(length=40), nullable=True),
    sa.Column('trace_id', sa.String(length=40), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['customer_id'], ['master_data.customers.id'], name=op.f('fk_enquiries_customer_id')),
    sa.ForeignKeyConstraint(['owner_user_id'], ['identity.users.id'], name=op.f('fk_enquiries_owner_user_id')),
    sa.ForeignKeyConstraint(['source_message_id'], ['integration.mail_messages.id'], name=op.f('fk_enquiries_source_message_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_enquiries')),
    sa.UniqueConstraint('source_message_id', name=op.f('uq_enquiries_source_message_id')),
    schema='sales'
    )
    op.create_table('enquiry_lines',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('enquiry_id', sa.String(length=40), nullable=False),
    sa.Column('line_no', sa.Integer(), nullable=False),
    sa.Column('item_id', sa.String(length=40), nullable=True),
    sa.Column('product_text', sa.Text(), nullable=False),
    sa.Column('specifications', sa.Text(), nullable=True),
    sa.Column('drawing_refs', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('qty', sa.Numeric(), nullable=True),
    sa.Column('uom', sa.String(length=10), nullable=True),
    sa.Column('target_price', sa.Numeric(), nullable=True),
    sa.Column('match_confidence', sa.Numeric(), nullable=True),
    sa.Column('availability', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('leadtime', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('pricing', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('supply', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.CheckConstraint('qty IS NULL OR qty > 0', name=op.f('ck_enquiry_lines_qty_positive')),
    sa.CheckConstraint('target_price IS NULL OR target_price >= 0', name=op.f('ck_enquiry_lines_target_price_non_negative')),
    sa.ForeignKeyConstraint(['enquiry_id'], ['sales.enquiries.id'], name=op.f('fk_enquiry_lines_enquiry_id')),
    sa.ForeignKeyConstraint(['item_id'], ['master_data.items.id'], name=op.f('fk_enquiry_lines_item_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_enquiry_lines')),
    sa.UniqueConstraint('enquiry_id', 'line_no', name=op.f('uq_enquiry_lines_enquiry_id_line_no')),
    schema='sales'
    )
    op.create_table('opportunities',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('enquiry_id', sa.String(length=40), nullable=False),
    sa.Column('customer_id', sa.String(length=40), nullable=True),
    sa.Column('stage', sa.String(length=20), nullable=False),
    sa.Column('value', sa.Numeric(), nullable=True),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('owner_user_id', sa.String(length=40), nullable=True),
    sa.Column('lost_reason', sa.String(length=30), nullable=True),
    sa.Column('lost_detail', sa.Text(), nullable=True),
    sa.Column('competitor', sa.String(length=200), nullable=True),
    sa.Column('customer_po_ref', sa.String(length=80), nullable=True),
    sa.Column('sales_order_ref', sa.String(length=40), nullable=True),
    sa.Column('stage_history', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name=op.f('ck_opportunities_currency_iso')),
    sa.CheckConstraint("stage <> 'lost' OR lost_reason IS NOT NULL", name=op.f('ck_opportunities_lost_requires_reason')),
    sa.CheckConstraint("stage IN ('new', 'qualified', 'quoted', 'negotiation', 'won', 'lost')", name=op.f('ck_opportunities_stage')),
    sa.CheckConstraint('value IS NULL OR value >= 0', name=op.f('ck_opportunities_value_non_negative')),
    sa.ForeignKeyConstraint(['customer_id'], ['master_data.customers.id'], name=op.f('fk_opportunities_customer_id')),
    sa.ForeignKeyConstraint(['enquiry_id'], ['sales.enquiries.id'], name=op.f('fk_opportunities_enquiry_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_opportunities')),
    sa.UniqueConstraint('enquiry_id', name=op.f('uq_opportunities_enquiry_id')),
    schema='sales'
    )
    op.create_table('quotations',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('enquiry_id', sa.String(length=40), nullable=False),
    sa.Column('customer_id', sa.String(length=40), nullable=True),
    sa.Column('contact_email', sa.String(length=200), nullable=True),
    sa.Column('status', sa.String(length=30), nullable=False),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('subtotal', sa.Numeric(), nullable=False),
    sa.Column('tax_total', sa.Numeric(), nullable=False),
    sa.Column('grand_total', sa.Numeric(), nullable=False),
    sa.Column('validity_days', sa.Integer(), nullable=False),
    sa.Column('valid_until', sa.Date(), nullable=True),
    sa.Column('payment_terms', sa.String(length=200), nullable=True),
    sa.Column('delivery_terms', sa.String(length=200), nullable=True),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('exclusions', sa.Text(), nullable=True),
    sa.Column('drawing_refs', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('gaps', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('partial', sa.Boolean(), nullable=False),
    sa.Column('internal', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('policy_flags', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('salesperson_id', sa.String(length=40), nullable=True),
    sa.Column('content_hash', sa.String(length=64), nullable=True),
    sa.Column('pdf_artifact_id', sa.String(length=40), nullable=True),
    sa.Column('approval_id', sa.String(length=40), nullable=True),
    sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('sent_message_id', sa.String(length=250), nullable=True),
    sa.Column('workflow_id', sa.String(length=40), nullable=True),
    sa.Column('revision_history', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name=op.f('ck_quotations_currency_iso')),
    sa.CheckConstraint('grand_total = subtotal + tax_total', name=op.f('ck_quotations_totals_foot')),
    sa.CheckConstraint('scale(subtotal) <= 2 AND scale(tax_total) <= 2 AND scale(grand_total) <= 2', name=op.f('ck_quotations_totals_scale')),
    sa.CheckConstraint('subtotal >= 0 AND tax_total >= 0 AND grand_total >= 0', name=op.f('ck_quotations_totals_non_negative')),
    sa.CheckConstraint('validity_days > 0', name=op.f('ck_quotations_validity_positive')),
    sa.CheckConstraint('version >= 1', name=op.f('ck_quotations_version_positive')),
    sa.ForeignKeyConstraint(['approval_id'], ['governance.approvals.id'], name=op.f('fk_quotations_approval_id')),
    sa.ForeignKeyConstraint(['customer_id'], ['master_data.customers.id'], name=op.f('fk_quotations_customer_id')),
    sa.ForeignKeyConstraint(['enquiry_id'], ['sales.enquiries.id'], name=op.f('fk_quotations_enquiry_id')),
    sa.ForeignKeyConstraint(['pdf_artifact_id'], ['platform.artifacts.id'], name=op.f('fk_quotations_pdf_artifact_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_quotations')),
    schema='sales'
    )
    op.create_table('followups',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('quotation_id', sa.String(length=40), nullable=False),
    sa.Column('quotation_version', sa.Integer(), nullable=False),
    sa.Column('due_date', sa.Date(), nullable=False),
    sa.Column('kind', sa.String(length=10), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('draft_subject', sa.String(length=500), nullable=True),
    sa.Column('draft_body', sa.Text(), nullable=True),
    sa.Column('owner_user_id', sa.String(length=40), nullable=True),
    sa.Column('approval_id', sa.String(length=40), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['quotation_id'], ['sales.quotations.id'], name=op.f('fk_followups_quotation_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_followups')),
    sa.UniqueConstraint('quotation_id', 'quotation_version', 'kind', name=op.f('uq_followups_quotation_id_quotation_version_kind')),
    schema='sales'
    )
    op.create_table('quotation_lines',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('quotation_id', sa.String(length=40), nullable=False),
    sa.Column('line_no', sa.Integer(), nullable=False),
    sa.Column('item_id', sa.String(length=40), nullable=True),
    sa.Column('description', sa.Text(), nullable=False),
    sa.Column('qty', sa.Numeric(), nullable=True),
    sa.Column('uom', sa.String(length=10), nullable=True),
    sa.Column('unit_price', sa.Numeric(), nullable=True),
    sa.Column('amount', sa.Numeric(), nullable=True),
    sa.Column('gst_pct', sa.Numeric(), nullable=False),
    sa.Column('promised_date', sa.Date(), nullable=True),
    sa.Column('earliest_finish', sa.Date(), nullable=True),
    sa.Column('gap', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.CheckConstraint('amount IS NULL OR (amount >= 0 AND scale(amount) <= 2)', name=op.f('ck_quotation_lines_amount')),
    sa.CheckConstraint('gst_pct >= 0 AND gst_pct <= 100', name=op.f('ck_quotation_lines_gst_pct_range')),
    sa.CheckConstraint('qty IS NULL OR qty > 0', name=op.f('ck_quotation_lines_qty_positive')),
    sa.CheckConstraint('unit_price IS NULL OR (unit_price >= 0 AND scale(unit_price) <= 4)', name=op.f('ck_quotation_lines_unit_price')),
    sa.ForeignKeyConstraint(['item_id'], ['master_data.items.id'], name=op.f('fk_quotation_lines_item_id')),
    sa.ForeignKeyConstraint(['quotation_id'], ['sales.quotations.id'], name=op.f('fk_quotation_lines_quotation_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_quotation_lines')),
    sa.UniqueConstraint('quotation_id', 'line_no', name=op.f('uq_quotation_lines_quotation_id_line_no')),
    schema='sales'
    )
    op.create_index(op.f('ix_sales_enquiries_customer_id'), 'enquiries', ['customer_id'], unique=False, schema='sales')
    op.create_index(op.f('ix_sales_enquiries_owner_user_id'), 'enquiries', ['owner_user_id'], unique=False, schema='sales')
    op.create_index(op.f('ix_sales_enquiries_trace_id'), 'enquiries', ['trace_id'], unique=False, schema='sales')
    op.create_index(op.f('ix_sales_enquiry_lines_enquiry_id'), 'enquiry_lines', ['enquiry_id'], unique=False, schema='sales')
    op.create_index(op.f('ix_sales_enquiry_lines_item_id'), 'enquiry_lines', ['item_id'], unique=False, schema='sales')
    op.create_index(op.f('ix_sales_opportunities_customer_id'), 'opportunities', ['customer_id'], unique=False, schema='sales')
    op.create_index(op.f('ix_sales_quotations_approval_id'), 'quotations', ['approval_id'], unique=False, schema='sales')
    op.create_index(op.f('ix_sales_quotations_customer_id'), 'quotations', ['customer_id'], unique=False, schema='sales')
    op.create_index(op.f('ix_sales_quotations_enquiry_id'), 'quotations', ['enquiry_id'], unique=False, schema='sales')
    op.create_index(op.f('ix_sales_followups_quotation_id'), 'followups', ['quotation_id'], unique=False, schema='sales')
    op.create_index(op.f('ix_sales_quotation_lines_item_id'), 'quotation_lines', ['item_id'], unique=False, schema='sales')
    op.create_index(op.f('ix_sales_quotation_lines_quotation_id'), 'quotation_lines', ['quotation_id'], unique=False, schema='sales')
    # ### end Alembic commands ###


def downgrade() -> None:
    # ### generated from app.models ###
    op.drop_index(op.f('ix_sales_quotation_lines_quotation_id'), table_name='quotation_lines', schema='sales')
    op.drop_index(op.f('ix_sales_quotation_lines_item_id'), table_name='quotation_lines', schema='sales')
    op.drop_index(op.f('ix_sales_followups_quotation_id'), table_name='followups', schema='sales')
    op.drop_index(op.f('ix_sales_quotations_enquiry_id'), table_name='quotations', schema='sales')
    op.drop_index(op.f('ix_sales_quotations_customer_id'), table_name='quotations', schema='sales')
    op.drop_index(op.f('ix_sales_quotations_approval_id'), table_name='quotations', schema='sales')
    op.drop_index(op.f('ix_sales_opportunities_customer_id'), table_name='opportunities', schema='sales')
    op.drop_index(op.f('ix_sales_enquiry_lines_item_id'), table_name='enquiry_lines', schema='sales')
    op.drop_index(op.f('ix_sales_enquiry_lines_enquiry_id'), table_name='enquiry_lines', schema='sales')
    op.drop_index(op.f('ix_sales_enquiries_trace_id'), table_name='enquiries', schema='sales')
    op.drop_index(op.f('ix_sales_enquiries_owner_user_id'), table_name='enquiries', schema='sales')
    op.drop_index(op.f('ix_sales_enquiries_customer_id'), table_name='enquiries', schema='sales')
    op.drop_table('quotation_lines', schema='sales')
    op.drop_table('followups', schema='sales')
    op.drop_table('quotations', schema='sales')
    op.drop_table('opportunities', schema='sales')
    op.drop_table('enquiry_lines', schema='sales')
    op.drop_table('enquiries', schema='sales')
    # ### end Alembic commands ###
