"""Manual upload metadata and active/pending references."""

import sqlalchemy as sa
from alembic import op

revision = "0003_devices_and_manuals"
down_revision = "0002_auth_and_ownership"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "documents",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("device_id", sa.Uuid(), sa.ForeignKey("devices.id", ondelete="SET NULL")),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("staging_key", sa.String(255), nullable=False, unique=True),
        sa.Column("storage_key", sa.String(255), nullable=False, unique=True),
        sa.Column("file_size", sa.Integer(), nullable=False),
        sa.Column("file_hash", sa.String(64)),
        sa.Column("page_count", sa.Integer()),
        sa.Column("processing_status", sa.String(32), nullable=False),
        sa.Column("processing_error", sa.String(255)),
        sa.Column("upload_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("cleanup_pending", sa.Boolean(), nullable=False),
        sa.Column("staging_cleaned_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "processing_status IN ('uploading', 'awaiting_processing', 'ready', 'failed')",
            name="ck_document_status",
        ),
        sa.CheckConstraint("file_size > 0", name="ck_document_positive_size"),
    )
    op.create_index("ix_documents_device_id", "documents", ["device_id"])
    op.create_index("ix_documents_cleanup_pending", "documents", ["cleanup_pending"])
    op.add_column("devices", sa.Column("active_document_id", sa.Uuid()))
    op.add_column("devices", sa.Column("pending_document_id", sa.Uuid()))
    op.create_foreign_key(
        "fk_device_active_document",
        "devices",
        "documents",
        ["active_document_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_device_pending_document",
        "devices",
        "documents",
        ["pending_document_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade():
    op.drop_constraint("fk_device_pending_document", "devices", type_="foreignkey")
    op.drop_constraint("fk_device_active_document", "devices", type_="foreignkey")
    op.drop_column("devices", "pending_document_id")
    op.drop_column("devices", "active_document_id")
    op.drop_table("documents")
