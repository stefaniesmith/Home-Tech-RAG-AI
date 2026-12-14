"""Optional curated device icon; NULL follows the category default."""

import sqlalchemy as sa
from alembic import op

revision = "0005_device_icons"
down_revision = "0004_ingestion"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("devices", sa.Column("icon", sa.String(32), nullable=True))


def downgrade():
    op.drop_column("devices", "icon")
