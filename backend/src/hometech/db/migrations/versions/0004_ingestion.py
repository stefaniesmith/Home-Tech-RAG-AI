"""Durable ingestion jobs, published index generations, and citation passages."""

import sqlalchemy as sa
from alembic import op

revision = "0004_ingestion"
down_revision = "0003_devices_and_manuals"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("ck_document_status", "documents", type_="check")
    op.create_check_constraint(
        "ck_document_status",
        "documents",
        "processing_status IN ('uploading', 'awaiting_processing', 'processing', 'ready', 'failed')",
    )
    for column in [
        sa.Column("index_run_id", sa.Uuid()),
        sa.Column("index_collection", sa.String(120)),
        sa.Column("pipeline_fingerprint", sa.String(64)),
        sa.Column("chunk_count", sa.Integer()),
        sa.Column(
            "vector_cleanup_pending", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    ]:
        op.add_column("documents", column)
    op.alter_column("documents", "vector_cleanup_pending", server_default=None)
    op.create_index("ix_documents_vector_cleanup_pending", "documents", ["vector_cleanup_pending"])
    op.create_table(
        "ingestion_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "document_id",
            sa.Uuid(),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column(
            "available_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("lease_token", sa.Uuid()),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("collection", sa.String(120), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "state IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')",
            name="ck_ingestion_state",
        ),
    )
    op.create_index("ix_ingestion_jobs_document_id", "ingestion_jobs", ["document_id"])
    op.create_index(
        "ix_ingestion_one_active",
        "ingestion_jobs",
        ["document_id"],
        unique=True,
        postgresql_where=sa.text("state IN ('queued', 'running')"),
    )
    op.create_table(
        "document_chunks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "document_id",
            sa.Uuid(),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("index_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("section", sa.String(255)),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False),
    )
    op.create_index("ix_document_chunks_document_id", "document_chunks", ["document_id"])
    op.create_index("ix_document_chunks_index_id", "document_chunks", ["index_id"])
    op.create_index("ix_chunk_run_ordinal", "document_chunks", ["index_id", "ordinal"], unique=True)


def downgrade():
    op.drop_table("document_chunks")
    op.drop_table("ingestion_jobs")
    op.drop_index("ix_documents_vector_cleanup_pending", table_name="documents")
    for column in (
        "vector_cleanup_pending",
        "chunk_count",
        "pipeline_fingerprint",
        "index_collection",
        "index_run_id",
    ):
        op.drop_column("documents", column)
    op.execute(
        "UPDATE documents SET processing_status = 'awaiting_processing' WHERE processing_status = 'processing'"
    )
    op.drop_constraint("ck_document_status", "documents", type_="check")
    op.create_check_constraint(
        "ck_document_status",
        "documents",
        "processing_status IN ('uploading', 'awaiting_processing', 'ready', 'failed')",
    )
