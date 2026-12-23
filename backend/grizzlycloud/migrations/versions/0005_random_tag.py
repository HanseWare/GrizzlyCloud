"""Let a tag play one random title of its playlist."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade() -> None:
    op.add_column(
        "tags", sa.Column("shuffle", sa.Boolean(), server_default=sa.false(), nullable=False)
    )


def downgrade() -> None:
    with op.batch_alter_table("tags") as table:
        table.drop_column("shuffle")
