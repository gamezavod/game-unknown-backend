import json
import os
import subprocess
import sys
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.world.generator import generate_cell, world_frontier
from app.world.progress import new_progress, protected_cells
from app.world.state import SaveGame


def test_flooding_migration_preserves_saves_and_backfills_server_metadata() -> None:
    url = make_url(os.environ["TEST_DATABASE_URL"])
    if not (url.database or "").endswith("_test"):
        raise RuntimeError("Migration tests require an isolated _test database")
    schema = "flooding_migration_" + uuid4().hex
    base = create_engine(url)
    scoped = create_engine(
        url.update_query_dict({"options": f"-csearch_path={schema}"})
    )
    with base.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    environment = {
        **os.environ,
        "DATABASE_URL": scoped.url.render_as_string(hide_password=False),
    }

    def migrate(command: str, target: str) -> None:
        result = subprocess.run(
            [sys.executable, "-m", "alembic", command, target],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stderr

    progress = new_progress("migration-flood")
    start = protected_cells(progress.world)
    progress.world.cells.append(
        generate_cell(progress.world, world_frontier(progress.world)[0])
    )
    save = SaveGame(
        savedAt=999999999999999,
        serverSavedAt=999999999999999,
        revision=3,
        cloudPending=True,
        progress=progress,
    )
    legacy = save.model_dump(mode="json")
    legacy["progress"]["world"]["generatorVersion"] = 1
    unknown = save.model_dump(mode="json")
    unknown["progress"]["world"]["generatorVersion"] = 999
    v1 = {"schemaVersion": 1, "savedAt": 100, **progress.model_dump(mode="json")}
    snapshots = [
        save.model_dump(mode="json"),
        v1,
        legacy,
        unknown,
        {"schemaVersion": 999},
        {"world": {"cells": "broken"}},
    ]
    players = [uuid4() for _ in snapshots]
    try:
        migrate("upgrade", "004_match3")
        with scoped.begin() as connection:
            for player, data in zip(players, snapshots, strict=True):
                connection.execute(
                    text(
                        "INSERT INTO world_saves (player_id, data, server_saved_at) "
                        "VALUES (:player, cast(:data AS jsonb), 123456)"
                    ),
                    {"player": player, "data": json.dumps(data)},
                )
        for _ in range(2):
            migrate("upgrade", "head")
            with scoped.connect() as connection:
                for index, player in enumerate(players):
                    row = connection.execute(
                        text("SELECT * FROM world_saves WHERE player_id = :player"),
                        {"player": player},
                    ).one()
                    assert row.data == snapshots[index]
                    assert row.server_saved_at == row.last_seen_at == 123456
                    expected = (
                        start
                        if index < 3
                        else [[c.q, c.r] for c in progress.world.cells]
                        if index == 3
                        else []
                    )
                    assert row.protected_cells == expected
            migrate("downgrade", "004_match3")
            with scoped.connect() as connection:
                for player, data in zip(players, snapshots, strict=True):
                    row = connection.execute(
                        text("SELECT * FROM world_saves WHERE player_id = :player"),
                        {"player": player},
                    ).one()
                    assert row.data == data
                    assert row.server_saved_at == 123456
                    assert "last_seen_at" not in row._mapping
                    assert "protected_cells" not in row._mapping
    finally:
        scoped.dispose()
        with base.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        base.dispose()
