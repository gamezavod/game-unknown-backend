"""Серверное время посещения и защита стартовых клеток от затопления."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "005_island_flooding"
down_revision = "004_match3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "world_saves", sa.Column("last_seen_at", sa.BigInteger(), nullable=True)
    )
    op.add_column(
        "world_saves",
        sa.Column(
            "protected_cells",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    # Клиентские savedAt не используются. JSON сохранений, включая v1 и
    # повреждённые снимки, остаётся нетронутым. Для неизвестных генераторов
    # нельзя надёжно отличить стартовую сушу: защищаем все существующие клетки.
    op.execute("UPDATE world_saves SET last_seen_at = server_saved_at")
    op.execute(
        """
        WITH worlds AS (
            SELECT player_id,
                   coalesce(data->'progress'->'world', data->'world', '{}'::jsonb)
                       AS world
            FROM world_saves
        )
        UPDATE world_saves AS saves
        SET protected_cells = (
            SELECT coalesce(jsonb_agg(jsonb_build_array(cell->'q', cell->'r')),
                            '[]'::jsonb)
            FROM jsonb_array_elements(
                CASE WHEN jsonb_typeof(world->'cells') = 'array'
                     THEN world->'cells' ELSE '[]'::jsonb END
            ) AS cell
            WHERE CASE
                WHEN world->'generatorVersion' IN ('1'::jsonb, '2'::jsonb)
                     AND jsonb_typeof(cell->'q') = 'number'
                     AND jsonb_typeof(cell->'r') = 'number'
                THEN greatest(abs((cell->>'q')::numeric),
                              abs((cell->>'r')::numeric),
                              abs((cell->>'q')::numeric + (cell->>'r')::numeric)) <= 3
                ELSE true
            END
        )
        FROM worlds WHERE saves.player_id = worlds.player_id
        """
    )
    op.alter_column(
        "world_saves",
        "last_seen_at",
        nullable=False,
        server_default=sa.text("floor(extract(epoch FROM clock_timestamp()) * 1000)"),
    )
    op.create_check_constraint(
        "ck_world_last_seen_at", "world_saves", "last_seen_at >= 0"
    )


def downgrade() -> None:
    op.drop_constraint("ck_world_last_seen_at", "world_saves", type_="check")
    op.drop_column("world_saves", "protected_cells")
    op.drop_column("world_saves", "last_seen_at")
