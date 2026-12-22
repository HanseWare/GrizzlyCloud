"""Store per-tag refresh, forwarding and local claim state."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade() -> None:
    for name in ("live", "nocloud", "claimed"):
        op.add_column(
            "tags", sa.Column(name, sa.Boolean(), server_default=sa.false(), nullable=False)
        )


def downgrade() -> None:
    with op.batch_alter_table("tags") as table:
        for name in ("live", "nocloud", "claimed"):
            table.drop_column(name)
