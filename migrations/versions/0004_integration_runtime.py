"""integration and agent_runtime schemas: mail, threads, outbox, executions, tasks, workflows, traces

Revision ID: 0004_integration_runtime
Revises: 0003_governance_audit
Generated from app.models (frozen here; later model changes need a new revision).
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0004_integration_runtime"
down_revision = "0003_governance_audit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ### generated from app.models ###
    op.create_table('agent_controls',
    sa.Column('scope', sa.String(length=80), nullable=False),
    sa.Column('paused', sa.Boolean(), nullable=False),
    sa.Column('reason', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.PrimaryKeyConstraint('scope', name=op.f('pk_agent_controls')),
    schema='agent_runtime'
    )
    op.create_table('agent_runs',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('task_id', sa.String(length=40), nullable=True),
    sa.Column('agent_id', sa.String(length=10), nullable=True),
    sa.Column('purpose', sa.String(length=60), nullable=False),
    sa.Column('provider', sa.String(length=30), nullable=False),
    sa.Column('model', sa.String(length=60), nullable=False),
    sa.Column('prompt_hash', sa.String(length=64), nullable=False),
    sa.Column('input_tokens', sa.Integer(), nullable=False),
    sa.Column('output_tokens', sa.Integer(), nullable=False),
    sa.Column('cost_inr', sa.Numeric(), nullable=False),
    sa.Column('latency_ms', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('trace_id', sa.String(length=40), nullable=True),
    sa.Column('skills', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_agent_runs')),
    schema='agent_runtime'
    )
    op.create_table('job_locks',
    sa.Column('job_id', sa.String(length=20), nullable=False),
    sa.Column('locked_by', sa.String(length=80), nullable=True),
    sa.Column('locked_until', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_run_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_status', sa.String(length=20), nullable=True),
    sa.Column('last_detail', sa.Text(), nullable=True),
    sa.PrimaryKeyConstraint('job_id', name=op.f('pk_job_locks')),
    schema='agent_runtime'
    )
    op.create_table('skill_controls',
    sa.Column('skill_id', sa.String(length=12), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('reason', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.PrimaryKeyConstraint('skill_id', name=op.f('pk_skill_controls')),
    schema='agent_runtime'
    )
    op.create_table('skill_executions',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('skill_id', sa.String(length=12), nullable=False),
    sa.Column('skill_name', sa.String(length=60), nullable=False),
    sa.Column('skill_version', sa.String(length=20), nullable=False),
    sa.Column('skill_hash', sa.String(length=64), nullable=False),
    sa.Column('included', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('agent_id', sa.String(length=10), nullable=False),
    sa.Column('capability', sa.String(length=60), nullable=True),
    sa.Column('purpose', sa.String(length=60), nullable=True),
    sa.Column('task_id', sa.String(length=40), nullable=True),
    sa.Column('workflow_id', sa.String(length=40), nullable=True),
    sa.Column('trace_id', sa.String(length=40), nullable=True),
    sa.Column('provider', sa.String(length=30), nullable=True),
    sa.Column('model', sa.String(length=60), nullable=True),
    sa.Column('llm_calls', sa.Integer(), nullable=False),
    sa.Column('tools_invoked', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('tools_denied', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('input_tokens', sa.Integer(), nullable=False),
    sa.Column('output_tokens', sa.Integer(), nullable=False),
    sa.Column('duration_ms', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('error_code', sa.String(length=40), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_skill_executions')),
    schema='agent_runtime'
    )
    op.create_table('tasks',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('agent_id', sa.String(length=10), nullable=False),
    sa.Column('capability', sa.String(length=60), nullable=False),
    sa.Column('status', sa.String(length=30), nullable=False),
    sa.Column('priority', sa.Integer(), nullable=False),
    sa.Column('input', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('result', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('error', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('max_attempts', sa.Integer(), nullable=False),
    sa.Column('not_before', sa.DateTime(timezone=True), nullable=True),
    sa.Column('lease_owner', sa.String(length=80), nullable=True),
    sa.Column('lease_expires_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('timeout_s', sa.Integer(), nullable=False),
    sa.Column('deadline_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('idempotency_key', sa.String(length=200), nullable=True),
    sa.Column('workflow_id', sa.String(length=40), nullable=True),
    sa.Column('workflow_step', sa.String(length=60), nullable=True),
    sa.Column('parent_task_id', sa.String(length=40), nullable=True),
    sa.Column('requested_by', sa.String(length=40), nullable=True),
    sa.Column('trace_id', sa.String(length=40), nullable=True),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.CheckConstraint("status IN ('created', 'assigned', 'in_progress', 'retry_wait', 'blocked', 'waiting_peer', 'waiting_approval', 'completed', 'completed_with_gaps', 'failed', 'rejected', 'cancelled')", name=op.f('ck_tasks_status')),
    sa.CheckConstraint('attempts >= 0 AND max_attempts >= 1', name=op.f('ck_tasks_attempts')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_tasks')),
    sa.UniqueConstraint('idempotency_key', name=op.f('uq_tasks_idempotency_key')),
    schema='agent_runtime'
    )
    op.create_table('tool_calls',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('task_id', sa.String(length=40), nullable=True),
    sa.Column('agent_id', sa.String(length=10), nullable=True),
    sa.Column('tool_id', sa.String(length=20), nullable=False),
    sa.Column('tool_name', sa.String(length=80), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('error_code', sa.String(length=40), nullable=True),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('latency_ms', sa.Integer(), nullable=False),
    sa.Column('input_digest', sa.String(length=64), nullable=True),
    sa.Column('trace_id', sa.String(length=40), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_tool_calls')),
    schema='agent_runtime'
    )
    op.create_table('workflows',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('definition', sa.String(length=20), nullable=False),
    sa.Column('status', sa.String(length=30), nullable=False),
    sa.Column('current_step', sa.String(length=60), nullable=True),
    sa.Column('state', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('steps', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('trace_id', sa.String(length=40), nullable=False),
    sa.Column('parent_workflow_id', sa.String(length=40), nullable=True),
    sa.Column('entity_type', sa.String(length=40), nullable=True),
    sa.Column('entity_id', sa.String(length=40), nullable=True),
    sa.Column('wait_kind', sa.String(length=20), nullable=True),
    sa.Column('wait_key', sa.String(length=200), nullable=True),
    sa.Column('wake_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_workflows')),
    schema='agent_runtime'
    )
    op.create_table('conversation_threads',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('mailbox', sa.String(length=20), nullable=False),
    sa.Column('subject', sa.String(length=500), nullable=False),
    sa.Column('party_type', sa.String(length=10), nullable=True),
    sa.Column('party_id', sa.String(length=40), nullable=True),
    sa.Column('root_message_id', sa.String(length=250), nullable=True),
    sa.Column('last_message_id', sa.String(length=250), nullable=True),
    sa.Column('entity_type', sa.String(length=40), nullable=True),
    sa.Column('entity_id', sa.String(length=40), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_conversation_threads')),
    sa.UniqueConstraint('mailbox', 'root_message_id', name='uq_thread_root'),
    schema='integration'
    )
    op.create_table('events',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('event_type', sa.String(length=60), nullable=False),
    sa.Column('occurred_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('producer', sa.String(length=20), nullable=False),
    sa.Column('workflow_id', sa.String(length=40), nullable=True),
    sa.Column('trace_id', sa.String(length=40), nullable=True),
    sa.Column('severity', sa.String(length=10), nullable=False),
    sa.Column('dedupe_key', sa.String(length=250), nullable=False),
    sa.Column('entity_type', sa.String(length=40), nullable=True),
    sa.Column('entity_id', sa.String(length=40), nullable=True),
    sa.Column('entity_version', sa.Integer(), nullable=True),
    sa.Column('data_mode', sa.String(length=10), nullable=False),
    sa.Column('data', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('dispatched', sa.Boolean(), nullable=False),
    sa.Column('dispatch_attempts', sa.Integer(), nullable=False),
    sa.Column('next_attempt_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('dead_letter', sa.Boolean(), nullable=False),
    sa.Column('last_error', sa.Text(), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_events')),
    sa.UniqueConstraint('dedupe_key', name=op.f('uq_events_dedupe_key')),
    schema='integration'
    )
    op.create_table('idempotency_keys',
    sa.Column('key', sa.String(length=200), nullable=False),
    sa.Column('request_hash', sa.String(length=64), nullable=False),
    sa.Column('status_code', sa.Integer(), nullable=False),
    sa.Column('response', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('key', name=op.f('pk_idempotency_keys')),
    schema='integration'
    )
    op.create_table('mail_messages',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('provider_message_id', sa.String(length=250), nullable=False),
    sa.Column('mailbox', sa.String(length=20), nullable=False),
    sa.Column('direction', sa.String(length=10), nullable=False),
    sa.Column('thread_id', sa.String(length=40), nullable=True),
    sa.Column('in_reply_to', sa.String(length=250), nullable=True),
    sa.Column('from_addr', sa.String(length=250), nullable=False),
    sa.Column('to_addrs', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('cc_addrs', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('subject', sa.String(length=500), nullable=False),
    sa.Column('body_text', sa.Text(), nullable=False),
    sa.Column('attachment_ids', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('received_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('classification', sa.String(length=30), nullable=True),
    sa.Column('classification_confidence', sa.Numeric(), nullable=True),
    sa.Column('party_type', sa.String(length=10), nullable=True),
    sa.Column('party_id', sa.String(length=40), nullable=True),
    sa.Column('linked_entity_type', sa.String(length=40), nullable=True),
    sa.Column('linked_entity_id', sa.String(length=40), nullable=True),
    sa.Column('source', sa.String(length=20), nullable=False),
    sa.Column('processed', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.CheckConstraint("direction IN ('in', 'out')", name=op.f('ck_mail_messages_direction')),
    sa.CheckConstraint("mailbox IN ('sales', 'purchase')", name=op.f('ck_mail_messages_mailbox')),
    sa.ForeignKeyConstraint(['thread_id'], ['integration.conversation_threads.id'], name=op.f('fk_mail_messages_thread_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_mail_messages')),
    sa.UniqueConstraint('provider_message_id', name=op.f('uq_mail_messages_provider_message_id')),
    schema='integration'
    )
    op.create_table('executions',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('execution_key', sa.String(length=250), nullable=False),
    sa.Column('action_type', sa.String(length=40), nullable=False),
    sa.Column('approval_id', sa.String(length=40), nullable=True),
    sa.Column('artifact_id', sa.String(length=40), nullable=False),
    sa.Column('artifact_version', sa.Integer(), nullable=False),
    sa.Column('recipient', sa.String(length=200), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('provider_message_id', sa.String(length=200), nullable=True),
    sa.Column('target_mode', sa.String(length=20), nullable=False),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('trace_id', sa.String(length=40), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('row_version', sa.Integer(), nullable=False),
    sa.CheckConstraint("status IN ('pending', 'sent', 'failed', 'blocked')", name=op.f('ck_executions_status')),
    sa.CheckConstraint('attempts >= 0', name=op.f('ck_executions_attempts')),
    sa.ForeignKeyConstraint(['approval_id'], ['governance.approvals.id'], name=op.f('fk_executions_approval_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_executions')),
    sa.UniqueConstraint('execution_key', name=op.f('uq_executions_execution_key')),
    schema='integration'
    )
    op.create_index(op.f('ix_agent_runtime_agent_runs_task_id'), 'agent_runs', ['task_id'], unique=False, schema='agent_runtime')
    op.create_index(op.f('ix_agent_runtime_skill_executions_agent_id'), 'skill_executions', ['agent_id'], unique=False, schema='agent_runtime')
    op.create_index(op.f('ix_agent_runtime_skill_executions_created_at'), 'skill_executions', ['created_at'], unique=False, schema='agent_runtime')
    op.create_index(op.f('ix_agent_runtime_skill_executions_skill_id'), 'skill_executions', ['skill_id'], unique=False, schema='agent_runtime')
    op.create_index(op.f('ix_agent_runtime_skill_executions_task_id'), 'skill_executions', ['task_id'], unique=False, schema='agent_runtime')
    op.create_index(op.f('ix_agent_runtime_skill_executions_trace_id'), 'skill_executions', ['trace_id'], unique=False, schema='agent_runtime')
    op.create_index(op.f('ix_agent_runtime_tasks_trace_id'), 'tasks', ['trace_id'], unique=False, schema='agent_runtime')
    op.create_index(op.f('ix_agent_runtime_tasks_workflow_id'), 'tasks', ['workflow_id'], unique=False, schema='agent_runtime')
    op.create_index('ix_tasks_lease', 'tasks', ['lease_expires_at'], unique=False, schema='agent_runtime', postgresql_where=sa.text("status = 'in_progress'"))
    op.create_index('ix_tasks_queue', 'tasks', ['status', 'priority', 'not_before'], unique=False, schema='agent_runtime')
    op.create_index(op.f('ix_agent_runtime_tool_calls_task_id'), 'tool_calls', ['task_id'], unique=False, schema='agent_runtime')
    op.create_index(op.f('ix_integration_conversation_threads_party_id'), 'conversation_threads', ['party_id'], unique=False, schema='integration')
    op.create_index('ix_events_pending', 'events', ['occurred_at'], unique=False, schema='integration', postgresql_where=sa.text('dispatched = false AND dead_letter = false'))
    op.create_index(op.f('ix_integration_events_entity_type'), 'events', ['entity_type', 'entity_id'], unique=False, schema='integration')
    op.create_index(op.f('ix_integration_events_event_type'), 'events', ['event_type'], unique=False, schema='integration')
    op.create_index(op.f('ix_integration_mail_messages_party_id'), 'mail_messages', ['party_id'], unique=False, schema='integration')
    op.create_index(op.f('ix_integration_mail_messages_received_at'), 'mail_messages', ['received_at'], unique=False, schema='integration')
    op.create_index(op.f('ix_integration_mail_messages_thread_id'), 'mail_messages', ['thread_id'], unique=False, schema='integration')
    op.create_index(op.f('ix_integration_executions_approval_id'), 'executions', ['approval_id'], unique=False, schema='integration')
    # ### end Alembic commands ###


def downgrade() -> None:
    # ### generated from app.models ###
    op.drop_index(op.f('ix_integration_executions_approval_id'), table_name='executions', schema='integration')
    op.drop_index(op.f('ix_integration_mail_messages_thread_id'), table_name='mail_messages', schema='integration')
    op.drop_index(op.f('ix_integration_mail_messages_received_at'), table_name='mail_messages', schema='integration')
    op.drop_index(op.f('ix_integration_mail_messages_party_id'), table_name='mail_messages', schema='integration')
    op.drop_index(op.f('ix_integration_events_event_type'), table_name='events', schema='integration')
    op.drop_index(op.f('ix_integration_events_entity_type'), table_name='events', schema='integration')
    op.drop_index('ix_events_pending', table_name='events', schema='integration', postgresql_where=sa.text('dispatched = false AND dead_letter = false'))
    op.drop_index(op.f('ix_integration_conversation_threads_party_id'), table_name='conversation_threads', schema='integration')
    op.drop_index(op.f('ix_agent_runtime_tool_calls_task_id'), table_name='tool_calls', schema='agent_runtime')
    op.drop_index('ix_tasks_queue', table_name='tasks', schema='agent_runtime')
    op.drop_index('ix_tasks_lease', table_name='tasks', schema='agent_runtime', postgresql_where=sa.text("status = 'in_progress'"))
    op.drop_index(op.f('ix_agent_runtime_tasks_workflow_id'), table_name='tasks', schema='agent_runtime')
    op.drop_index(op.f('ix_agent_runtime_tasks_trace_id'), table_name='tasks', schema='agent_runtime')
    op.drop_index(op.f('ix_agent_runtime_skill_executions_trace_id'), table_name='skill_executions', schema='agent_runtime')
    op.drop_index(op.f('ix_agent_runtime_skill_executions_task_id'), table_name='skill_executions', schema='agent_runtime')
    op.drop_index(op.f('ix_agent_runtime_skill_executions_skill_id'), table_name='skill_executions', schema='agent_runtime')
    op.drop_index(op.f('ix_agent_runtime_skill_executions_created_at'), table_name='skill_executions', schema='agent_runtime')
    op.drop_index(op.f('ix_agent_runtime_skill_executions_agent_id'), table_name='skill_executions', schema='agent_runtime')
    op.drop_index(op.f('ix_agent_runtime_agent_runs_task_id'), table_name='agent_runs', schema='agent_runtime')
    op.drop_table('executions', schema='integration')
    op.drop_table('mail_messages', schema='integration')
    op.drop_table('idempotency_keys', schema='integration')
    op.drop_table('events', schema='integration')
    op.drop_table('conversation_threads', schema='integration')
    op.drop_table('workflows', schema='agent_runtime')
    op.drop_table('tool_calls', schema='agent_runtime')
    op.drop_table('tasks', schema='agent_runtime')
    op.drop_table('skill_executions', schema='agent_runtime')
    op.drop_table('skill_controls', schema='agent_runtime')
    op.drop_table('job_locks', schema='agent_runtime')
    op.drop_table('agent_runs', schema='agent_runtime')
    op.drop_table('agent_controls', schema='agent_runtime')
    # ### end Alembic commands ###
