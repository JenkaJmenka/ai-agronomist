"""kb_chunks table: the agronomist knowledge base (ADR-066 sections 5 and 6.2).

Revision ID: 042
Revises: 041
Create Date: 2026-12-15

One row per knowledge-base chunk, shared (tenant_id NULL) or per tenant /
greenhouse. ``scope_key`` is a derived, non-null column ('shared', 't:<tenant>'
or 't:<tenant>|g:<greenhouse>') so that the unique index on
(scope_key, chunk_id) also holds for shared rows, where tenant_id is NULL.

Dual vector backend, as in migration 002: on PostgreSQL the extension
``vector`` is created first and ``embedding`` is a pgvector Vector(1024); on
any other dialect (SQLite dev and tests) it is JSON. The embedding may be
NULL (per-site chunks, and every chunk before its first embedding).

NO vector index of any kind: search is exact (ADR-066 section 5.3), and
migration 027 records what an index built on an empty table cost. No CHECK on
``collection`` (ADR-066 section 4.2).

Additive only: creates one table and three indexes, touches no existing table.
downgrade() drops the indexes and the table and leaves the vector extension
installed (shared resource, as in 002). Literals are hard-coded on purpose: a
migration must not import src/.
"""

from alembic import op
import sqlalchemy as sa

revision = "042"
down_revision = "041"
branch_labels = None
depends_on = None

_TABLE = "kb_chunks"
_UQ_SCOPE_CHUNK = "uq_kb_chunks_scope_chunk"
_IX_COLLECTION_DETECTOR = "ix_kb_chunks_collection_detector"
_IX_TENANT_GH = "ix_kb_chunks_tenant_gh"

# Frozen at migration time; matches src.db.models.KB_EMBEDDING_DIM when this
# revision was written. Do NOT import it.
EMBEDDING_DIM = 1024

POSTGRES_DIALECT_NAME = "postgresql"


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == POSTGRES_DIALECT_NAME


def _embedding_column_type() -> sa.types.TypeEngine:
    if _is_postgres():
        # Lazy import: pgvector only required on the PostgreSQL path.
        from pgvector.sqlalchemy import Vector
        return Vector(EMBEDDING_DIM)
    return sa.JSON()


def upgrade() -> None:
    if _is_postgres():
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        _TABLE,
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("scope_key", sa.String(520), nullable=False),
        sa.Column("chunk_id", sa.String(255), nullable=False),
        sa.Column("tenant_id", sa.String(255), nullable=True),
        sa.Column("greenhouse_id", sa.String(255), nullable=True),
        sa.Column("collection", sa.String(64), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("licence", sa.String(64), nullable=False),
        sa.Column("licence_status", sa.String(16), nullable=False),
        sa.Column("text_origin", sa.String(16), nullable=False),
        sa.Column("language", sa.String(8), nullable=False),
        sa.Column("crop", sa.String(64), nullable=True),
        sa.Column("stage", sa.String(64), nullable=True),
        sa.Column("detector", sa.String(64), nullable=True),
        sa.Column("sensor_type", sa.String(64), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("review_status", sa.String(16), nullable=False),
        sa.Column("reviewed_by", sa.String(255), nullable=True),
        sa.Column("review_date", sa.Date(), nullable=True),
        sa.Column("stale_review", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("text_hash", sa.String(64), nullable=False),
        sa.Column("embedding", _embedding_column_type(), nullable=True),
        sa.Column("embedding_model", sa.String(128), nullable=True),
        sa.Column("source_path", sa.String(512), nullable=True),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "review_status IN ('unreviewed', 'reviewed', 'rejected')",
            name="ck_kb_chunks_review_status",
        ),
        sa.CheckConstraint(
            "review_status <> 'reviewed' OR (reviewed_by IS NOT NULL AND review_date IS NOT NULL)",
            name="ck_kb_chunks_reviewed_has_reviewer",
        ),
        sa.CheckConstraint(
            "length(source) > 0",
            name="ck_kb_chunks_source_not_empty",
        ),
        sa.CheckConstraint(
            "licence_status IN ('unchecked', 'checked')",
            name="ck_kb_chunks_licence_status",
        ),
        sa.CheckConstraint(
            "greenhouse_id IS NULL OR tenant_id IS NOT NULL",
            name="ck_kb_chunks_greenhouse_needs_tenant",
        ),
    )
    op.create_index(_UQ_SCOPE_CHUNK, _TABLE, ["scope_key", "chunk_id"], unique=True)
    op.create_index(_IX_COLLECTION_DETECTOR, _TABLE, ["collection", "detector"])
    op.create_index(_IX_TENANT_GH, _TABLE, ["tenant_id", "greenhouse_id"])


def downgrade() -> None:
    op.drop_index(_IX_TENANT_GH, table_name=_TABLE)
    op.drop_index(_IX_COLLECTION_DETECTOR, table_name=_TABLE)
    op.drop_index(_UQ_SCOPE_CHUNK, table_name=_TABLE)
    op.drop_table(_TABLE)
    # The vector extension is intentionally left installed (shared resource).
