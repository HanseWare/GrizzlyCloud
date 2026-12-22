"""Store tag artwork and preserve the titles heard at playback time."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    op.add_column("tags", sa.Column("image_id", sa.String))
    op.add_column("events", sa.Column("title", sa.String))
    op.add_column("events", sa.Column("media_id", sa.String))
    op.create_table(
        "plays",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("box", sa.String, nullable=False),
        sa.Column("ruid", sa.String),
        sa.Column("title", sa.String),
        sa.Column("started", sa.String, nullable=False),
        sa.Column("ended", sa.String),
    )
    op.create_index("ix_plays_started", "plays", ["started"])
    op.create_index("ix_plays_current", "plays", ["box", "ended"])
    op.create_index("ix_events_box_id", "events", ["box", "id"])


def downgrade() -> None:
    op.drop_index("ix_events_box_id", table_name="events")
    op.drop_table("plays")
    op.drop_column("events", "media_id")
    op.drop_column("events", "title")
    op.drop_column("tags", "image_id")
