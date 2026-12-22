"""Keep browser resume positions private to each local account."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    op.create_table(
        "progress",
        sa.Column("media_id", sa.String, primary_key=True),
        sa.Column("account", sa.String, primary_key=True),
        sa.Column("position_ms", sa.Integer, nullable=False),
        sa.Column("finished", sa.Boolean, nullable=False),
        sa.Column("updated_at", sa.String, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("progress")
