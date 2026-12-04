"""versioned policies and policy-bound approvals (Stage 2, S-5)

Additive only. Implementation doc §16.3.33 ("policy_value versioned, effective_from"), JR-SEC-05 ("Policy edits
versioned and audited"), UI-PL-06 ("Versioned forms; change requires reason"):

* governance.policy_versions: append-only history, one row per version (who, why, sign-off reference, effective
  from). UPDATE/DELETE rejected by the existing audit.reject_mutation() trigger; the runtime role gets SELECT, INSERT.
* governance.policies: + version (current effective version, default 1) and effective_from.
* governance.approvals: + policy_versions (jsonb, default {}): the policy versions an approval's requirement was
  derived from, so a later policy change re-derives it instead of silently approving under another version.
* Backfill: every existing policy row becomes version 1 (its current value, effective from its creation time,
  reason "baseline before versioning"). No value is changed and no row is deleted.

Revision ID: 0015_policy_versions
Revises: 0014_sfu_open_uniqueness
Create Date: 2026-12-04 10:00:00
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0015_policy_versions'
down_revision = '0014_sfu_open_uniqueness'
branch_labels = None
depends_on = None

APP = "agents_app"


def _if_role(role: str, sql: str) -> None:
    body = sql.replace("'", "''")
    op.execute(f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') THEN EXECUTE '{body}'; "
               f"END IF; END $$;")


def upgrade() -> None:
    op.add_column('policies', sa.Column('version', sa.Integer(), server_default=sa.text('1'), nullable=False),
                  schema='governance')
    op.add_column('policies', sa.Column('effective_from', sa.DateTime(timezone=True), nullable=True), schema='governance')
    op.create_check_constraint(op.f('ck_policies_version_positive'), 'policies', 'version >= 1', schema='governance')
    op.add_column('approvals', sa.Column('policy_versions', postgresql.JSONB(astext_type=sa.Text()),
                                         server_default=sa.text("'{}'::jsonb"), nullable=False), schema='governance')

    op.create_table(
        'policy_versions',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('key', sa.String(length=80), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('value', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('effective_from', sa.DateTime(timezone=True), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('sign_off_ref', sa.String(length=200), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_by', sa.String(length=64), nullable=False),
        sa.CheckConstraint('version >= 1', name=op.f('ck_policy_versions_version_positive')),
        sa.CheckConstraint('length(trim(reason)) > 0', name=op.f('ck_policy_versions_reason_present')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_policy_versions')),
        sa.UniqueConstraint('key', 'version', name='uq_policy_versions_key_version'),
        schema='governance',
    )
    op.create_index(op.f('ix_governance_policy_versions_key'), 'policy_versions', ['key'], unique=False,
                    schema='governance')
    op.execute("CREATE TRIGGER trg_policy_versions_immutable BEFORE UPDATE OR DELETE ON governance.policy_versions "
               "FOR EACH ROW EXECUTE FUNCTION audit.reject_mutation()")
    op.execute("COMMENT ON TABLE governance.policy_versions IS 'Append-only policy history (S-5, JR-SEC-05). "
               "UPDATE/DELETE rejected by trigger; runtime role has SELECT, INSERT only.'")
    _if_role(APP, f"REVOKE UPDATE, DELETE ON governance.policy_versions FROM {APP}")
    _if_role(APP, f"GRANT SELECT, INSERT ON governance.policy_versions TO {APP}")
    _if_role(APP, f"GRANT USAGE, SELECT ON SEQUENCE governance.policy_versions_id_seq TO {APP}")

    op.execute("""
        INSERT INTO governance.policy_versions (key, version, value, effective_from, reason, sign_off_ref, created_at, created_by)
        SELECT key, 1, value, COALESCE(created_at, now()), 'baseline before versioning (migration 0015)', NULL, now(), 'system'
        FROM governance.policies
    """)
    op.execute("UPDATE governance.policies SET effective_from = COALESCE(created_at, now()) WHERE effective_from IS NULL")


def downgrade() -> None:
    # The history table is dropped only on an explicit downgrade (development); the trigger blocks row deletes, not DROP.
    op.execute("DROP TRIGGER IF EXISTS trg_policy_versions_immutable ON governance.policy_versions")
    op.drop_index(op.f('ix_governance_policy_versions_key'), table_name='policy_versions', schema='governance')
    op.drop_table('policy_versions', schema='governance')
    op.drop_column('approvals', 'policy_versions', schema='governance')
    op.drop_constraint(op.f('ck_policies_version_positive'), 'policies', schema='governance', type_='check')
    op.drop_column('policies', 'effective_from', schema='governance')
    op.drop_column('policies', 'version', schema='governance')
