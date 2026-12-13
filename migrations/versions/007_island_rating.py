"""Публичные показатели островов отдельно от сохранений."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "007_island_rating"
down_revision = "006_gamezavod_accounts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("world_saves", sa.Column("public_id", sa.Uuid()))
    op.add_column("world_saves", sa.Column("island_score", sa.Integer()))
    op.add_column("world_saves", sa.Column("island_card", JSONB()))
    op.create_unique_constraint(
        "uq_world_saves_public_id", "world_saves", ["public_id"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_world_saves_public_id", "world_saves", type_="unique")
    op.drop_column("world_saves", "island_card")
    op.drop_column("world_saves", "island_score")
    op.drop_column("world_saves", "public_id")
