"""kb_chunk_reviews table and kb_chunks.reviewed_text_hash (ADR-066 sections 15.3 and 15.4).

Revision ID: 043
Revises: 042
Create Date: 2026-12-15

``kb_chunk_reviews`` is the append-only record of review decisions made on the
review page (approve, reject) and of the resets an ingest makes when a decided
text changed (ingest_reset). No code updates or deletes a row of it. The
foreign key to ``kb_chunks`` has no ON DELETE action: kb_chunks rows are
retired, never deleted.

``kb_chunks.reviewed_text_hash`` holds the text_hash a page decision was made
on; NULL for a row never decided on the page.

Additive only: adds one nullable column to kb_chunks and creates one table and
one index; touches no existing row. SQLite and PostgreSQL: no dialect
branching. Literals are hard-coded on purpose: a migration must not import src/.
"""

from alembic import op
import sqlalchemy as sa

revision = "043"
down_revision = "042"
branch_labels = None
depends_on = None

_CHUNKS = "kb_chunks"
_COLUMN = "reviewed_text_hash"
_TABLE = "kb_chunk_reviews"
_INDEX = "ix_kb_chunk_reviews_chunk"


def upgrade() -> None:
    op.add_column(_CHUNKS, sa.Column(_COLUMN, sa.String(64), nullable=True))
    op.create_table(
        _TABLE,
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "chunk_row_id", sa.String(36), sa.ForeignKey("kb_chunks.id"), nullable=False
        ),
        sa.Column("scope_key", sa.String(520), nullable=False),
        sa.Column("chunk_id", sa.String(255), nullable=False),
        sa.Column("chunk_version", sa.Integer(), nullable=False),
        sa.Column("text_hash", sa.String(64), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("previous_status", sa.String(16), nullable=False),
        sa.Column("new_status", sa.String(16), nullable=False),
        sa.Column("reviewer_id", sa.String(255), nullable=False),
        sa.Column("credential_key_id", sa.String(255), nullable=True),
        sa.Column("credential_name", sa.String(255), nullable=True),
        sa.Column("note", sa.String(1000), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "action IN ('approve', 'reject', 'ingest_reset')",
            name="ck_kb_chunk_reviews_action",
        ),
    )
    op.create_index(_INDEX, _TABLE, ["chunk_row_id", "created_at"])


def downgrade() -> None:
    op.drop_index(_INDEX, table_name=_TABLE)
    op.drop_table(_TABLE)
    with op.batch_alter_table(_CHUNKS) as batch:
        batch.drop_column(_COLUMN)
