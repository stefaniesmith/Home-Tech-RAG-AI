"""Separate editable first and last names."""

import sqlalchemy as sa
from alembic import op

revision = "0006_profile_names"
down_revision = "0005_device_icons"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("first_name", sa.String(80), nullable=True))
    op.add_column("users", sa.Column("last_name", sa.String(80), nullable=True))

    # Populate required fields once for accounts created before this migration.
    op.execute(
        "UPDATE users SET first_name = split_part(name, ' ', 1), "
        "last_name = CASE WHEN strpos(name, ' ') > 0 "
        "THEN substr(name, strpos(name, ' ') + 1) ELSE '' END"
    )
    op.alter_column("users", "first_name", nullable=False)
    op.alter_column("users", "last_name", nullable=False)


def downgrade():
    op.drop_column("users", "last_name")
    op.drop_column("users", "first_name")
