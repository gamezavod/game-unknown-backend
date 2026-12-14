"""Связь острова с проверенным аккаунтом GameZavod. Старые миры остаются гостевыми."""

import sqlalchemy as sa
from alembic import op

revision = "006_gamezavod_accounts"
down_revision = "005_island_flooding"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("world_saves", sa.Column("gamezavod_id", sa.String(128)))
    op.create_unique_constraint(
        "uq_world_saves_gamezavod_id", "world_saves", ["gamezavod_id"]
    )


def downgrade() -> None:
    if op.get_bind().scalar(
        sa.text(
            "SELECT EXISTS(SELECT 1 FROM world_saves WHERE gamezavod_id IS NOT NULL)"
        )
    ):
        raise RuntimeError("Откат потеряет связь сохранений с аккаунтами GameZavod")
    op.drop_constraint("uq_world_saves_gamezavod_id", "world_saves", type_="unique")
    op.drop_column("world_saves", "gamezavod_id")
