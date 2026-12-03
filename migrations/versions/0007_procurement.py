"""procurement schema: AG-04 requirements, PRs, RFQs, supplier quotes, comparisons, POs

Revision ID: 0007_procurement
Revises: 0006_sales
Generated from app.models (frozen here; later model changes need a new revision).
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0007_procurement"
down_revision = "0006_sales"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ### generated from app.models ###
    op.create_table('supplier_performance',
    sa.Column('supplier_id', sa.String(length=40), nullable=False),
    sa.Column('otd_pct', sa.Numeric(), nullable=True),
    sa.Column('on_time', sa.Integer(), nullable=False),
    sa.Column('due', sa.Integer(), nullable=False),
    sa.Column('incidents_12m', sa.Integer(), nullable=False),
    sa.Column('open_incidents', sa.Integer(), nullable=False),
    sa.Column('delay_repeats', sa.Integer(), nullable=False),
    sa.Column('computed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['supplier_id'], ['master_data.suppliers.id'], name=op.f('fk_supplier_performance_supplier_id')),
    sa.PrimaryKeyConstraint('supplier_id', name=op.f('pk_supplier_performance')),
    schema='procurement'
    )
    op.create_table('procurement_requirements',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('shortage_id', sa.String(length=40), nullable=True),
    sa.Column('item_id', sa.String(length=40), nullable=True),
    sa.Column('plant', sa.String(length=10), nullable=False),
    sa.Column('qty', sa.Numeric(), nullable=True),
    sa.Column('uom', sa.String(length=10), nullable=True),
    sa.Column('need_by', sa.Date(), nullable=True),
    sa.Column('demand_ref', sa.String(length=60), nullable=True),
    sa.Column('demand_type', sa.String(length=20), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('dedupe_key', sa.String(length=200), nullable=False),
    sa.Column('pr_id', sa.String(length=40), nullable=True),
    sa.Column('trace_id', sa.String(length=40), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.CheckConstraint("demand_type IN ('provisional', 'confirmed')", name=op.f('ck_procurement_requirements_demand_type')),
    sa.CheckConstraint("status IN ('open', 'converted', 'cancelled')", name=op.f('ck_procurement_requirements_status')),
    sa.CheckConstraint('qty IS NULL OR qty > 0', name=op.f('ck_procurement_requirements_qty_positive')),
    sa.ForeignKeyConstraint(['item_id'], ['master_data.items.id'], name=op.f('fk_procurement_requirements_item_id')),
    sa.ForeignKeyConstraint(['shortage_id'], ['master_data.material_shortages.id'], name=op.f('fk_procurement_requirements_shortage_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_procurement_requirements')),
    schema='procurement'
    )
    op.create_table('purchase_requisitions',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('source', sa.String(length=20), nullable=False),
    sa.Column('requirement_id', sa.String(length=40), nullable=True),
    sa.Column('shortage_id', sa.String(length=40), nullable=True),
    sa.Column('demand_ref', sa.String(length=60), nullable=True),
    sa.Column('demand_status', sa.String(length=20), nullable=False),
    sa.Column('plant', sa.String(length=10), nullable=False),
    sa.Column('reason', sa.Text(), nullable=True),
    sa.Column('calculation', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('missing_fields', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('validation', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('requested_by', sa.String(length=40), nullable=True),
    sa.Column('dedupe_key', sa.String(length=200), nullable=True),
    sa.Column('workflow_id', sa.String(length=40), nullable=True),
    sa.Column('trace_id', sa.String(length=40), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.CheckConstraint("demand_status IN ('provisional', 'confirmed', 'cancelled')", name=op.f('ck_purchase_requisitions_demand_status')),
    sa.CheckConstraint("source IN ('shortage', 'manual')", name=op.f('ck_purchase_requisitions_source')),
    sa.ForeignKeyConstraint(['requirement_id'], ['procurement.procurement_requirements.id'], name=op.f('fk_purchase_requisitions_requirement_id')),
    sa.ForeignKeyConstraint(['shortage_id'], ['master_data.material_shortages.id'], name=op.f('fk_purchase_requisitions_shortage_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_purchase_requisitions')),
    sa.UniqueConstraint('dedupe_key', name=op.f('uq_purchase_requisitions_dedupe_key')),
    schema='procurement'
    )
    op.create_table('pr_lines',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('pr_id', sa.String(length=40), nullable=False),
    sa.Column('item_id', sa.String(length=40), nullable=True),
    sa.Column('item_text', sa.Text(), nullable=True),
    sa.Column('spec', sa.Text(), nullable=True),
    sa.Column('shortage_qty', sa.Numeric(), nullable=True),
    sa.Column('qty', sa.Numeric(), nullable=True),
    sa.Column('uom', sa.String(length=10), nullable=True),
    sa.Column('need_by', sa.Date(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.CheckConstraint('qty IS NULL OR qty > 0', name=op.f('ck_pr_lines_qty_positive')),
    sa.CheckConstraint('shortage_qty IS NULL OR shortage_qty >= 0', name=op.f('ck_pr_lines_shortage_non_negative')),
    sa.ForeignKeyConstraint(['item_id'], ['master_data.items.id'], name=op.f('fk_pr_lines_item_id')),
    sa.ForeignKeyConstraint(['pr_id'], ['procurement.purchase_requisitions.id'], name=op.f('fk_pr_lines_pr_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_pr_lines')),
    schema='procurement'
    )
    op.create_table('rfqs',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('pr_id', sa.String(length=40), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('due_date', sa.Date(), nullable=True),
    sa.Column('item_id', sa.String(length=40), nullable=True),
    sa.Column('qty', sa.Numeric(), nullable=True),
    sa.Column('uom', sa.String(length=10), nullable=True),
    sa.Column('need_by', sa.Date(), nullable=True),
    sa.Column('spec', sa.Text(), nullable=True),
    sa.Column('delivery_place', sa.String(length=200), nullable=False),
    sa.Column('approval_id', sa.String(length=40), nullable=True),
    sa.Column('content_hash', sa.String(length=64), nullable=True),
    sa.Column('workflow_id', sa.String(length=40), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.CheckConstraint('qty IS NULL OR qty > 0', name=op.f('ck_rfqs_qty_positive')),
    sa.CheckConstraint('version >= 1', name=op.f('ck_rfqs_version_positive')),
    sa.ForeignKeyConstraint(['approval_id'], ['governance.approvals.id'], name=op.f('fk_rfqs_approval_id')),
    sa.ForeignKeyConstraint(['item_id'], ['master_data.items.id'], name=op.f('fk_rfqs_item_id')),
    sa.ForeignKeyConstraint(['pr_id'], ['procurement.purchase_requisitions.id'], name=op.f('fk_rfqs_pr_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_rfqs')),
    schema='procurement'
    )
    op.create_table('comparisons',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('rfq_id', sa.String(length=40), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('weights', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('recommended_supplier_id', sa.String(length=40), nullable=True),
    sa.Column('recommendation_reasons', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('selected_supplier_id', sa.String(length=40), nullable=True),
    sa.Column('selected_quotation_id', sa.String(length=40), nullable=True),
    sa.Column('selection_reason', sa.Text(), nullable=True),
    sa.Column('selection_approval_id', sa.String(length=40), nullable=True),
    sa.Column('content_hash', sa.String(length=64), nullable=True),
    sa.Column('as_of', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['rfq_id'], ['procurement.rfqs.id'], name=op.f('fk_comparisons_rfq_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_comparisons')),
    sa.UniqueConstraint('rfq_id', name=op.f('uq_comparisons_rfq_id')),
    schema='procurement'
    )
    op.create_table('rfq_suppliers',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('rfq_id', sa.String(length=40), nullable=False),
    sa.Column('supplier_id', sa.String(length=40), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('email_subject', sa.String(length=500), nullable=True),
    sa.Column('email_body', sa.Text(), nullable=True),
    sa.Column('thread_id', sa.String(length=40), nullable=True),
    sa.Column('sent_message_id', sa.String(length=250), nullable=True),
    sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('reminders_sent', sa.Integer(), nullable=False),
    sa.Column('exception_reason', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['rfq_id'], ['procurement.rfqs.id'], name=op.f('fk_rfq_suppliers_rfq_id')),
    sa.ForeignKeyConstraint(['supplier_id'], ['master_data.suppliers.id'], name=op.f('fk_rfq_suppliers_supplier_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_rfq_suppliers')),
    sa.UniqueConstraint('rfq_id', 'supplier_id', name=op.f('uq_rfq_suppliers_rfq_id_supplier_id')),
    schema='procurement'
    )
    op.create_table('supplier_quotations',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('rfq_id', sa.String(length=40), nullable=True),
    sa.Column('supplier_id', sa.String(length=40), nullable=True),
    sa.Column('status', sa.String(length=30), nullable=False),
    sa.Column('source_type', sa.String(length=10), nullable=False),
    sa.Column('source_message_id', sa.String(length=40), nullable=True),
    sa.Column('source_artifact_id', sa.String(length=40), nullable=True),
    sa.Column('item_id', sa.String(length=40), nullable=True),
    sa.Column('qty', sa.Numeric(), nullable=True),
    sa.Column('uom', sa.String(length=10), nullable=True),
    sa.Column('unit_price', sa.Numeric(), nullable=True),
    sa.Column('currency', sa.String(length=3), nullable=True),
    sa.Column('freight', sa.Numeric(), nullable=True),
    sa.Column('other_charges', sa.Numeric(), nullable=True),
    sa.Column('tax_amount', sa.Numeric(), nullable=True),
    sa.Column('tax_pct', sa.Numeric(), nullable=True),
    sa.Column('total', sa.Numeric(), nullable=True),
    sa.Column('lead_time_days', sa.Integer(), nullable=True),
    sa.Column('payment_terms', sa.String(length=200), nullable=True),
    sa.Column('credit_days', sa.Integer(), nullable=True),
    sa.Column('advance_pct', sa.Numeric(), nullable=True),
    sa.Column('valid_until', sa.Date(), nullable=True),
    sa.Column('spec_match', sa.String(length=10), nullable=True),
    sa.Column('spec_deviation', sa.Text(), nullable=True),
    sa.Column('landed_unit_cost', sa.Numeric(), nullable=True),
    sa.Column('landed_components', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('field_sources', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('missing_fields', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('conflicts', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('confidence', sa.Numeric(), nullable=True),
    sa.Column('reviewed_by', sa.String(length=40), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.CheckConstraint("currency IS NULL OR currency ~ '^[A-Z]{3}$'", name=op.f('ck_supplier_quotations_currency_iso')),
    sa.CheckConstraint("source_type IN ('email', 'pdf', 'xlsx')", name=op.f('ck_supplier_quotations_source_type')),
    sa.CheckConstraint('(unit_price IS NULL OR unit_price >= 0) AND (freight IS NULL OR freight >= 0) AND (other_charges IS NULL OR other_charges >= 0) AND (tax_amount IS NULL OR tax_amount >= 0) AND (total IS NULL OR total >= 0)', name=op.f('ck_supplier_quotations_amounts_non_negative')),
    sa.CheckConstraint('qty IS NULL OR qty > 0', name=op.f('ck_supplier_quotations_qty_positive')),
    sa.ForeignKeyConstraint(['item_id'], ['master_data.items.id'], name=op.f('fk_supplier_quotations_item_id')),
    sa.ForeignKeyConstraint(['rfq_id'], ['procurement.rfqs.id'], name=op.f('fk_supplier_quotations_rfq_id')),
    sa.ForeignKeyConstraint(['source_artifact_id'], ['platform.artifacts.id'], name=op.f('fk_supplier_quotations_source_artifact_id')),
    sa.ForeignKeyConstraint(['source_message_id'], ['integration.mail_messages.id'], name=op.f('fk_supplier_quotations_source_message_id')),
    sa.ForeignKeyConstraint(['supplier_id'], ['master_data.suppliers.id'], name=op.f('fk_supplier_quotations_supplier_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_supplier_quotations')),
    schema='procurement'
    )
    op.create_table('comparison_rows',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('comparison_id', sa.String(length=40), nullable=False),
    sa.Column('supplier_quotation_id', sa.String(length=40), nullable=False),
    sa.Column('supplier_id', sa.String(length=40), nullable=True),
    sa.Column('eligible', sa.Boolean(), nullable=False),
    sa.Column('ineligible_reason', sa.Text(), nullable=True),
    sa.Column('scores', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('total_score', sa.Numeric(), nullable=True),
    sa.Column('rank', sa.Integer(), nullable=True),
    sa.Column('recommended', sa.Boolean(), nullable=False),
    sa.Column('columns', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('risk_flags', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['comparison_id'], ['procurement.comparisons.id'], name=op.f('fk_comparison_rows_comparison_id')),
    sa.ForeignKeyConstraint(['supplier_id'], ['master_data.suppliers.id'], name=op.f('fk_comparison_rows_supplier_id')),
    sa.ForeignKeyConstraint(['supplier_quotation_id'], ['procurement.supplier_quotations.id'], name=op.f('fk_comparison_rows_supplier_quotation_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_comparison_rows')),
    schema='procurement'
    )
    op.create_table('purchase_orders',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('supplier_id', sa.String(length=40), nullable=False),
    sa.Column('comparison_id', sa.String(length=40), nullable=False),
    sa.Column('supplier_quotation_id', sa.String(length=40), nullable=False),
    sa.Column('pr_id', sa.String(length=40), nullable=False),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('subtotal', sa.Numeric(), nullable=False),
    sa.Column('freight', sa.Numeric(), nullable=False),
    sa.Column('tax_total', sa.Numeric(), nullable=False),
    sa.Column('grand_total', sa.Numeric(), nullable=False),
    sa.Column('payment_terms', sa.String(length=200), nullable=True),
    sa.Column('delivery_place', sa.String(length=200), nullable=True),
    sa.Column('need_by', sa.Date(), nullable=True),
    sa.Column('committed_date', sa.Date(), nullable=True),
    sa.Column('eta', sa.Date(), nullable=True),
    sa.Column('content_hash', sa.String(length=64), nullable=True),
    sa.Column('approval_id', sa.String(length=40), nullable=True),
    sa.Column('pdf_artifact_id', sa.String(length=40), nullable=True),
    sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('sent_message_id', sa.String(length=250), nullable=True),
    sa.Column('thread_id', sa.String(length=40), nullable=True),
    sa.Column('erp_ref', sa.String(length=40), nullable=True),
    sa.Column('workflow_id', sa.String(length=40), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name=op.f('ck_purchase_orders_currency_iso')),
    sa.CheckConstraint('grand_total = subtotal + freight + tax_total', name=op.f('ck_purchase_orders_totals_foot')),
    sa.CheckConstraint('scale(subtotal) <= 2 AND scale(freight) <= 2 AND scale(tax_total) <= 2 AND scale(grand_total) <= 2', name=op.f('ck_purchase_orders_totals_scale')),
    sa.CheckConstraint('subtotal >= 0 AND freight >= 0 AND tax_total >= 0 AND grand_total >= 0', name=op.f('ck_purchase_orders_totals_non_negative')),
    sa.CheckConstraint('version >= 1', name=op.f('ck_purchase_orders_version_positive')),
    sa.ForeignKeyConstraint(['approval_id'], ['governance.approvals.id'], name=op.f('fk_purchase_orders_approval_id')),
    sa.ForeignKeyConstraint(['comparison_id'], ['procurement.comparisons.id'], name=op.f('fk_purchase_orders_comparison_id')),
    sa.ForeignKeyConstraint(['pdf_artifact_id'], ['platform.artifacts.id'], name=op.f('fk_purchase_orders_pdf_artifact_id')),
    sa.ForeignKeyConstraint(['pr_id'], ['procurement.purchase_requisitions.id'], name=op.f('fk_purchase_orders_pr_id')),
    sa.ForeignKeyConstraint(['supplier_id'], ['master_data.suppliers.id'], name=op.f('fk_purchase_orders_supplier_id')),
    sa.ForeignKeyConstraint(['supplier_quotation_id'], ['procurement.supplier_quotations.id'], name=op.f('fk_purchase_orders_supplier_quotation_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_purchase_orders')),
    schema='procurement'
    )
    op.create_table('delay_records',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('po_id', sa.String(length=40), nullable=False),
    sa.Column('committed_date', sa.Date(), nullable=True),
    sa.Column('new_eta', sa.Date(), nullable=True),
    sa.Column('slip_days', sa.Integer(), nullable=False),
    sa.Column('severity', sa.String(length=10), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('affected', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('followup_draft', sa.Text(), nullable=True),
    sa.Column('workflow_id', sa.String(length=40), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['po_id'], ['procurement.purchase_orders.id'], name=op.f('fk_delay_records_po_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_delay_records')),
    schema='procurement'
    )
    op.create_table('po_confirmations',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('po_id', sa.String(length=40), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('eta', sa.Date(), nullable=True),
    sa.Column('source_message_id', sa.String(length=40), nullable=True),
    sa.Column('source_text', sa.Text(), nullable=True),
    sa.Column('recorded_by', sa.String(length=40), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['po_id'], ['procurement.purchase_orders.id'], name=op.f('fk_po_confirmations_po_id')),
    sa.ForeignKeyConstraint(['source_message_id'], ['integration.mail_messages.id'], name=op.f('fk_po_confirmations_source_message_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_po_confirmations')),
    schema='procurement'
    )
    op.create_table('po_lines',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('po_id', sa.String(length=40), nullable=False),
    sa.Column('line_no', sa.Integer(), nullable=False),
    sa.Column('item_id', sa.String(length=40), nullable=False),
    sa.Column('description', sa.Text(), nullable=False),
    sa.Column('qty', sa.Numeric(), nullable=False),
    sa.Column('uom', sa.String(length=10), nullable=False),
    sa.Column('unit_price', sa.Numeric(), nullable=False),
    sa.Column('amount', sa.Numeric(), nullable=False),
    sa.Column('gst_pct', sa.Numeric(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.CheckConstraint('amount >= 0 AND scale(amount) <= 2', name=op.f('ck_po_lines_amount')),
    sa.CheckConstraint('gst_pct >= 0 AND gst_pct <= 100', name=op.f('ck_po_lines_gst_pct_range')),
    sa.CheckConstraint('qty > 0', name=op.f('ck_po_lines_qty_positive')),
    sa.CheckConstraint('unit_price >= 0 AND scale(unit_price) <= 4', name=op.f('ck_po_lines_unit_price')),
    sa.ForeignKeyConstraint(['item_id'], ['master_data.items.id'], name=op.f('fk_po_lines_item_id')),
    sa.ForeignKeyConstraint(['po_id'], ['procurement.purchase_orders.id'], name=op.f('fk_po_lines_po_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_po_lines')),
    sa.UniqueConstraint('po_id', 'line_no', name=op.f('uq_po_lines_po_id_line_no')),
    schema='procurement'
    )
    op.create_index(op.f('ix_procurement_procurement_requirements_demand_ref'), 'procurement_requirements', ['demand_ref'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_procurement_requirements_item_id'), 'procurement_requirements', ['item_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_procurement_requirements_pr_id'), 'procurement_requirements', ['pr_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_procurement_requirements_shortage_id'), 'procurement_requirements', ['shortage_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_procurement_requirements_trace_id'), 'procurement_requirements', ['trace_id'], unique=False, schema='procurement')
    op.create_index('uq_procurement_requirements_dedupe_open', 'procurement_requirements', ['dedupe_key'], unique=True, schema='procurement', postgresql_where=sa.text("status = 'open'"))
    op.create_index(op.f('ix_procurement_purchase_requisitions_requirement_id'), 'purchase_requisitions', ['requirement_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_purchase_requisitions_shortage_id'), 'purchase_requisitions', ['shortage_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_purchase_requisitions_trace_id'), 'purchase_requisitions', ['trace_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_pr_lines_item_id'), 'pr_lines', ['item_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_pr_lines_pr_id'), 'pr_lines', ['pr_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_rfqs_approval_id'), 'rfqs', ['approval_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_rfqs_item_id'), 'rfqs', ['item_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_rfqs_pr_id'), 'rfqs', ['pr_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_rfqs_status'), 'rfqs', ['status', 'due_date'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_rfq_suppliers_rfq_id'), 'rfq_suppliers', ['rfq_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_rfq_suppliers_supplier_id'), 'rfq_suppliers', ['supplier_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_supplier_quotations_rfq_id'), 'supplier_quotations', ['rfq_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_supplier_quotations_source_message_id'), 'supplier_quotations', ['source_message_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_supplier_quotations_status'), 'supplier_quotations', ['status'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_supplier_quotations_supplier_id'), 'supplier_quotations', ['supplier_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_comparison_rows_comparison_id'), 'comparison_rows', ['comparison_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_comparison_rows_supplier_quotation_id'), 'comparison_rows', ['supplier_quotation_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_purchase_orders_approval_id'), 'purchase_orders', ['approval_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_purchase_orders_comparison_id'), 'purchase_orders', ['comparison_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_purchase_orders_eta'), 'purchase_orders', ['eta'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_purchase_orders_pr_id'), 'purchase_orders', ['pr_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_purchase_orders_status'), 'purchase_orders', ['status'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_purchase_orders_supplier_id'), 'purchase_orders', ['supplier_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_delay_records_po_id'), 'delay_records', ['po_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_po_confirmations_po_id'), 'po_confirmations', ['po_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_po_lines_item_id'), 'po_lines', ['item_id'], unique=False, schema='procurement')
    op.create_index(op.f('ix_procurement_po_lines_po_id'), 'po_lines', ['po_id'], unique=False, schema='procurement')
    # ### end Alembic commands ###


def downgrade() -> None:
    # ### generated from app.models ###
    op.drop_index(op.f('ix_procurement_po_lines_po_id'), table_name='po_lines', schema='procurement')
    op.drop_index(op.f('ix_procurement_po_lines_item_id'), table_name='po_lines', schema='procurement')
    op.drop_index(op.f('ix_procurement_po_confirmations_po_id'), table_name='po_confirmations', schema='procurement')
    op.drop_index(op.f('ix_procurement_delay_records_po_id'), table_name='delay_records', schema='procurement')
    op.drop_index(op.f('ix_procurement_purchase_orders_supplier_id'), table_name='purchase_orders', schema='procurement')
    op.drop_index(op.f('ix_procurement_purchase_orders_status'), table_name='purchase_orders', schema='procurement')
    op.drop_index(op.f('ix_procurement_purchase_orders_pr_id'), table_name='purchase_orders', schema='procurement')
    op.drop_index(op.f('ix_procurement_purchase_orders_eta'), table_name='purchase_orders', schema='procurement')
    op.drop_index(op.f('ix_procurement_purchase_orders_comparison_id'), table_name='purchase_orders', schema='procurement')
    op.drop_index(op.f('ix_procurement_purchase_orders_approval_id'), table_name='purchase_orders', schema='procurement')
    op.drop_index(op.f('ix_procurement_comparison_rows_supplier_quotation_id'), table_name='comparison_rows', schema='procurement')
    op.drop_index(op.f('ix_procurement_comparison_rows_comparison_id'), table_name='comparison_rows', schema='procurement')
    op.drop_index(op.f('ix_procurement_supplier_quotations_supplier_id'), table_name='supplier_quotations', schema='procurement')
    op.drop_index(op.f('ix_procurement_supplier_quotations_status'), table_name='supplier_quotations', schema='procurement')
    op.drop_index(op.f('ix_procurement_supplier_quotations_source_message_id'), table_name='supplier_quotations', schema='procurement')
    op.drop_index(op.f('ix_procurement_supplier_quotations_rfq_id'), table_name='supplier_quotations', schema='procurement')
    op.drop_index(op.f('ix_procurement_rfq_suppliers_supplier_id'), table_name='rfq_suppliers', schema='procurement')
    op.drop_index(op.f('ix_procurement_rfq_suppliers_rfq_id'), table_name='rfq_suppliers', schema='procurement')
    op.drop_index(op.f('ix_procurement_rfqs_status'), table_name='rfqs', schema='procurement')
    op.drop_index(op.f('ix_procurement_rfqs_pr_id'), table_name='rfqs', schema='procurement')
    op.drop_index(op.f('ix_procurement_rfqs_item_id'), table_name='rfqs', schema='procurement')
    op.drop_index(op.f('ix_procurement_rfqs_approval_id'), table_name='rfqs', schema='procurement')
    op.drop_index(op.f('ix_procurement_pr_lines_pr_id'), table_name='pr_lines', schema='procurement')
    op.drop_index(op.f('ix_procurement_pr_lines_item_id'), table_name='pr_lines', schema='procurement')
    op.drop_index(op.f('ix_procurement_purchase_requisitions_trace_id'), table_name='purchase_requisitions', schema='procurement')
    op.drop_index(op.f('ix_procurement_purchase_requisitions_shortage_id'), table_name='purchase_requisitions', schema='procurement')
    op.drop_index(op.f('ix_procurement_purchase_requisitions_requirement_id'), table_name='purchase_requisitions', schema='procurement')
    op.drop_index('uq_procurement_requirements_dedupe_open', table_name='procurement_requirements', schema='procurement', postgresql_where=sa.text("status = 'open'"))
    op.drop_index(op.f('ix_procurement_procurement_requirements_trace_id'), table_name='procurement_requirements', schema='procurement')
    op.drop_index(op.f('ix_procurement_procurement_requirements_shortage_id'), table_name='procurement_requirements', schema='procurement')
    op.drop_index(op.f('ix_procurement_procurement_requirements_pr_id'), table_name='procurement_requirements', schema='procurement')
    op.drop_index(op.f('ix_procurement_procurement_requirements_item_id'), table_name='procurement_requirements', schema='procurement')
    op.drop_index(op.f('ix_procurement_procurement_requirements_demand_ref'), table_name='procurement_requirements', schema='procurement')
    op.drop_table('po_lines', schema='procurement')
    op.drop_table('po_confirmations', schema='procurement')
    op.drop_table('delay_records', schema='procurement')
    op.drop_table('purchase_orders', schema='procurement')
    op.drop_table('comparison_rows', schema='procurement')
    op.drop_table('supplier_quotations', schema='procurement')
    op.drop_table('rfq_suppliers', schema='procurement')
    op.drop_table('comparisons', schema='procurement')
    op.drop_table('rfqs', schema='procurement')
    op.drop_table('pr_lines', schema='procurement')
    op.drop_table('purchase_requisitions', schema='procurement')
    op.drop_table('procurement_requirements', schema='procurement')
    op.drop_table('supplier_performance', schema='procurement')
    # ### end Alembic commands ###
