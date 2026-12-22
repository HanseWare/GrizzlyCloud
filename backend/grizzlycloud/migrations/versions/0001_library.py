"""Create the local library and tag associations."""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    op.create_table(
        "media",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("title", sa.String, nullable=False),
        sa.Column("audio_id", sa.Integer, nullable=False),
        sa.Column("size", sa.Integer, nullable=False),
        sa.Column("chapters", sa.Integer, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
    )
    op.create_table(
        "tags",
        sa.Column("ruid", sa.String, primary_key=True),
        sa.Column("name", sa.String, nullable=False),
        sa.Column("media_id", sa.String, sa.ForeignKey("media.id")),
    )
    op.create_table(
        "boxes",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("last_seen", sa.String, nullable=False),
    )
    op.create_table(
        "events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("kind", sa.String, nullable=False),
        sa.Column("ruid", sa.String),
        sa.Column("box", sa.String),
        sa.Column("detail", sa.String),
        sa.Column("at", sa.String, nullable=False),
    )


def downgrade() -> None:
    for name in ("events", "boxes", "tags", "media"):
        op.drop_table(name)
