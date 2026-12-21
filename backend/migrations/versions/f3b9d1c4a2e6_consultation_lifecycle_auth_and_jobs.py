"""consultation lifecycle, staff accounts, analysis jobs, audit events

Revision ID: f3b9d1c4a2e6
Revises: e8f2a6b41c07
Create Date: 2026-12-20 10:00:00.000000

- policy_documents gains the consultation lifecycle (status, opens_at, closes_at, updated_at) and
  text_export_restricted. Existing policies become "draft", so nothing becomes publicly visible or open
  for submissions by being migrated. Policies holding MyGov GODL comments (local-only research data) are
  marked text_export_restricted, so no download or report includes their comment text.
- import_runs gains options (column mapping, encoding) and requested_by.
- submitter_contacts: one comment can now carry the details of several submissions (identical texts are
  merged into one comment), so the unique key moves from comment_id to (comment_id, submission_ref).
- new tables: users, auth_sessions, analysis_jobs, audit_events.
Existing rows are kept; no column is dropped.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f3b9d1c4a2e6'
down_revision: Union[str, Sequence[str], None] = 'e8f2a6b41c07'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Names for constraints SQLite reports without one (the unnamed UNIQUE(comment_id) on submitter_contacts).
_NAMING = {"uq": "uq_%(table_name)s_%(column_0_name)s"}


def upgrade() -> None:
    with op.batch_alter_table('policy_documents') as b:
        b.add_column(sa.Column('status', sa.String(length=20), nullable=False, server_default='draft'))
        b.add_column(sa.Column('opens_at', sa.DateTime(timezone=True), nullable=True))
        b.add_column(sa.Column('closes_at', sa.DateTime(timezone=True), nullable=True))
        b.add_column(sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True))
        b.add_column(sa.Column('text_export_restricted', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.execute(
        "UPDATE policy_documents SET text_export_restricted = 1 WHERE id IN ("
        " SELECT c.policy_document_id FROM comments c"
        " JOIN comment_source_metadata m ON m.comment_id = c.id"
        " WHERE lower(m.source_dataset) LIKE 'mygov%')"
    )

    with op.batch_alter_table('import_runs') as b:
        b.add_column(sa.Column('options', sa.JSON(), nullable=True))
        b.add_column(sa.Column('requested_by', sa.String(length=200), nullable=True))

    with op.batch_alter_table('submitter_contacts', recreate='always', naming_convention=_NAMING) as b:
        b.add_column(sa.Column('submission_ref', sa.String(length=200), nullable=True))
        b.drop_constraint('uq_submitter_contacts_comment_id', type_='unique')
        b.create_unique_constraint('uq_contact_per_submission', ['comment_id', 'submission_ref'])
        b.create_index('ix_submitter_contacts_comment_id', ['comment_id'], unique=False)

    op.create_table('users',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('username', sa.String(length=64), nullable=False),
    sa.Column('display_name', sa.String(length=200), nullable=True),
    sa.Column('role', sa.String(length=20), nullable=False),
    sa.Column('password_hash', sa.String(length=300), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('last_login_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('password_changed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('username')
    )
    op.create_table('auth_sessions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('token_hash')
    )
    op.create_index('ix_auth_sessions_user_id', 'auth_sessions', ['user_id'], unique=False)
    op.create_table('analysis_jobs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('policy_document_id', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('requested_by', sa.String(length=200), nullable=False),
    sa.Column('options', sa.JSON(), nullable=False),
    sa.Column('stages', sa.JSON(), nullable=False),
    sa.Column('result', sa.JSON(), nullable=False),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('comment_count', sa.Integer(), nullable=True),
    sa.Column('worker', sa.String(length=100), nullable=True),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['policy_document_id'], ['policy_documents.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_analysis_jobs_policy_document_id', 'analysis_jobs', ['policy_document_id'], unique=False)
    op.create_table('audit_events',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('actor', sa.String(length=200), nullable=False),
    sa.Column('action', sa.String(length=60), nullable=False),
    sa.Column('policy_document_id', sa.Integer(), nullable=True),
    sa.Column('details', sa.JSON(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['policy_document_id'], ['policy_documents.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_audit_events_action', 'audit_events', ['action'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_audit_events_action', table_name='audit_events')
    op.drop_table('audit_events')
    op.drop_index('ix_analysis_jobs_policy_document_id', table_name='analysis_jobs')
    op.drop_table('analysis_jobs')
    op.drop_index('ix_auth_sessions_user_id', table_name='auth_sessions')
    op.drop_table('auth_sessions')
    op.drop_table('users')
    with op.batch_alter_table('submitter_contacts', recreate='always') as b:
        b.drop_index('ix_submitter_contacts_comment_id')
        b.drop_constraint('uq_contact_per_submission', type_='unique')
        b.drop_column('submission_ref')
        b.create_unique_constraint('uq_submitter_contacts_comment_id', ['comment_id'])
    with op.batch_alter_table('import_runs') as b:
        b.drop_column('requested_by')
        b.drop_column('options')
    with op.batch_alter_table('policy_documents') as b:
        b.drop_column('text_export_restricted')
        b.drop_column('updated_at')
        b.drop_column('closes_at')
        b.drop_column('opens_at')
        b.drop_column('status')
