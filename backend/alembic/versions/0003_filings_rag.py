"""filings RAG: pgvector, documents, chunks (HNSW + full-text)

Revision ID: 0003_filings_rag
Revises: 0002_results_calendar
Create Date: 2026-11-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0003_filings_rag"
down_revision: str | None = "0002_results_calendar"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EMBED_DIM = 1536


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "filing_documents",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("symbol", sa.String(32), nullable=False),
        sa.Column("doc_type", sa.String(32), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("fiscal_year", sa.Integer(), nullable=True),
        sa.Column("quarter", sa.Integer(), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("local_path", sa.Text(), nullable=True),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("pages", sa.Integer(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name="pk_filing_documents"),
        sa.UniqueConstraint("sha256", name="uq_filing_documents_sha256"),
    )
    op.create_index("ix_filing_documents_symbol", "filing_documents", ["symbol"])
    op.create_table(
        "filing_chunks",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("symbol", sa.String(32), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("page_start", sa.Integer(), nullable=False),
        sa.Column("page_end", sa.Integer(), nullable=False),
        sa.Column("is_table", sa.Boolean(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(EMBED_DIM), nullable=False),
        sa.Column(
            "tsv",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('english', content)", persisted=True),
            nullable=True,
        ),
        sa.Column("meta", postgresql.JSONB(), nullable=False),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["filing_documents.id"],
            name="fk_filing_chunks_document_id_filing_documents",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_filing_chunks"),
    )
    op.create_index("ix_filing_chunks_document_id", "filing_chunks", ["document_id"])
    op.create_index("ix_filing_chunks_symbol", "filing_chunks", ["symbol"])
    op.create_index("ix_filing_chunks_tsv", "filing_chunks", ["tsv"], postgresql_using="gin")
    op.create_index(
        "ix_filing_chunks_embedding",
        "filing_chunks",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def downgrade() -> None:
    op.drop_table("filing_chunks")
    op.drop_table("filing_documents")
