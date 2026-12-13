import json
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from shift_setup import unlock_shift
from sqlalchemy.orm import Session

from app.db import get_engine
from app.match3.questions import DRAIN_QUESTIONS, QUESTION_BANK
from app.match3.state import ShiftId
from app.models import WorldSave
from app.world.generator import fog_preview, generate_cell, world_frontier
from app.world.progress import DAY_MS, advance_growth, flood_island, new_progress
from app.world.repository import WorldRepository
from app.world.schemas import StoredSave
from app.world.state import (
    Cell,
    GameProgress,
    Sapling,
    Terrain,
    decode_save,
    encode_save,
)


@pytest.mark.parametrize("days,expected", [(-1, 0), (0, 0), (1, 1), (3, 3), (1000, 4)])
def test_flooding_selects_only_opened_unprotected_land(
    days: int, expected: int
) -> None:
    progress = new_progress("flooding")
    protected = {c.key for c in progress.world.cells}
    terrains: tuple[Terrain, ...] = (
        "grass",
        "forest",
        "rock",
        "coast",
        "river",
        "water",
    )
    for q, terrain in enumerate(terrains):
        progress.world.cells.append(
            Cell(q=q, r=-100, type=terrain, state="visible", height=1.45)
        )
    progress.world.cells.append(
        Cell(q=6, r=-100, type="grass", state="visible", height=1.45, building="farm")
    )
    before = progress.model_copy(deep=True)
    flooded = flood_island(progress, protected, days)
    changed = [
        cell
        for cell, original in zip(flooded.world.cells, before.world.cells, strict=True)
        if cell != original
    ]
    assert len(changed) == expected
    assert all(c.type == "water" and c.height == 0.04 and c.r == -100 for c in changed)
    assert {c.q for c in changed} <= {0, 1, 2, 3}
    assert progress == before
    assert GameProgress.model_validate(flooded.model_dump()) == flooded
    assert flooded.floodedCells == [
        original
        for cell, original in zip(flooded.world.cells, before.world.cells, strict=True)
        if cell != original
    ]


def test_flooding_uses_random_sample_without_replacement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    progress = new_progress("random-flood")
    protected = {c.key for c in progress.world.cells}
    for _ in range(4):
        progress.world.cells.append(
            generate_cell(progress.world, world_frontier(progress.world)[0])
        )
    eligible = [c.key for c in progress.world.cells if c.key not in protected]

    def sample(
        self: object, population: list[tuple[int, int]], k: int
    ) -> list[tuple[int, int]]:
        assert set(population) == set(eligible)
        assert k == 2
        return [eligible[1], eligible[3]]

    monkeypatch.setattr("secrets.SystemRandom.sample", sample)
    flooded = flood_island(progress, protected, 2)
    assert {c.key for c in flooded.world.cells if c.type == "water"} == {
        eligible[1],
        eligible[3],
    }


def test_flooding_removes_saplings_before_offline_growth() -> None:
    progress = new_progress("sapling-flood")
    protected = {c.key for c in progress.world.cells}
    cell = generate_cell(progress.world, world_frontier(progress.world)[0])
    cell.type = "grass"
    progress.world.cells.append(cell)
    original = next(
        c for c in progress.world.cells if c.type == "grass" and not c.building
    )
    progress.saplings = [
        Sapling(q=c.q, r=c.r, plantedAt=0, growthDurationMs=10)
        for c in (cell, original)
    ]
    flooded = advance_growth(flood_island(progress, protected, 10), DAY_MS)
    assert not flooded.saplings
    assert next(c for c in flooded.world.cells if c.key == cell.key).type == "water"
    assert (
        next(c for c in flooded.world.cells if c.key == original.key).type == "forest"
    )
    assert len(progress.saplings) == 2


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    now = [1_800_000_000_000]
    monkeypatch.setattr(WorldRepository, "now_ms", lambda self: now[0])
    return now


def expanded_world(client: TestClient, count: int = 4) -> StoredSave:
    params = {"player_id": str(uuid4())}
    response = client.post("/game/session", params=params, json={"seed": "flood-api"})
    assert response.status_code == 200, response.text
    stored = StoredSave.model_validate_json(response.text)
    for _ in range(count):
        cell = next(c for c in stored.fogPreview if c.type != "river")
        response = client.post(
            "/game/actions",
            params=params,
            json={
                "action": {"type": "reveal", "position": {"q": cell.q, "r": cell.r}},
                "expectedServerSavedAt": stored.serverSavedAt,
            },
        )
        assert response.status_code == 200, response.text
        stored = StoredSave.model_validate_json(response.text)
    return stored


def water_keys(stored: StoredSave) -> set[tuple[int, int]]:
    return {
        c.key
        for c in decode_save(stored.data).progress.world.cells
        if c.type == "water"
    }


def load(
    client: TestClient, stored: StoredSave, path: str = "/game/progress"
) -> StoredSave:
    params = {"player_id": str(stored.playerId)}
    response = (
        client.post(path, params=params, json={})
        if path == "/game/session"
        else client.get(path, params=params)
    )
    assert response.status_code == 200, response.text
    return StoredSave.model_validate_json(response.text)


@pytest.mark.parametrize("question_index", range(len(DRAIN_QUESTIONS)))
def test_drainage_restores_original_cells_and_answers_once(
    client: TestClient, clock: list[int], question_index: int
) -> None:
    original = expanded_world(client, count=5)
    clock[0] += 5 * DAY_MS
    flooded = load(client, original)
    assert len(water_keys(flooded)) == 5
    params = {"player_id": str(flooded.playerId)}
    prefix = "/game/match3"
    assert client.get(f"{prefix}/state", params=params).json()["floodedCount"] == 5
    run_id = str(UUID(int=len(DRAIN_QUESTIONS) + question_index))
    payload = {
        "runId": run_id,
        "shiftId": "sawmill",
        "movesLeft": 17,
        "chargesLeft": 0,
        "collected": 0,
        "wet": {
            "dedicated": True,
            "target": 6,
            "remaining": [{"row": 2, "column": i} for i in range(4)],
            "cleared": 2,
        },
    }
    chips = ("log", "tree", "leaf", "acorn", "mushroom")
    board = [[chips[(row + col) % len(chips)] for col in range(8)] for row in range(8)]
    paused = client.post(
        f"{prefix}/pause", params=params, json=payload | {"board": board}
    )
    assert paused.status_code == 200, paused.text
    resumed = client.get(f"{prefix}/state", params=params).json()["activeRun"]
    assert resumed["wet"] == payload["wet"] and resumed["movesLeft"] == 17
    assert len(water_keys(load(client, flooded))) == 5

    finish = payload | {
        "movesLeft": 15,
        "legacyRevision": resumed["revision"],
        "wet": {"dedicated": True, "target": 6, "remaining": [], "cleared": 6},
    }
    result = client.post(f"{prefix}/results", params=params, json=finish)
    assert result.status_code == 200, result.text
    settled = result.json()
    assert settled["drain"] == {
        "dedicated": True,
        "byClearing": 3,
        "byPlan": 1,
        "target": 5,
        "remaining": 1,
    }
    assert settled["credited"] == 0
    card = DRAIN_QUESTIONS[question_index]
    assert settled["questionId"] == card.id
    endpoint = f"{prefix}/results/{run_id}/question"
    prompt = client.get(endpoint, params=params).json()
    assert prompt["id"] == card.id
    assert prompt["question"] == card.question
    assert prompt["answers"] == list(card.answers)
    answer = {"questionId": card.id, "answerNumber": card.correctAnswerNumber}
    feedback = client.post(endpoint, params=params, json=answer)
    assert feedback.status_code == 200, feedback.text
    assert feedback.json()["explanation"] == card.explanation
    assert (feedback.json()["drainedCells"], feedback.json()["floodedCount"]) == (1, 0)
    assert client.post(endpoint, params=params, json=answer).json() == feedback.json()
    assert (
        client.post(f"{prefix}/results", params=params, json=finish).json() == settled
    )
    final = decode_save(load(client, flooded).data).progress
    assert not final.floodedCells
    assert final.world == decode_save(original.data).progress.world
    assert final.completedShifts == 1


def test_ordinary_shift_can_drain_one_cell_and_preserve_loot(
    client: TestClient, clock: list[int]
) -> None:
    stored = expanded_world(client, count=1)
    clock[0] += DAY_MS
    flooded = load(client, stored)
    params = {"player_id": str(stored.playerId)}
    payload = {
        "runId": str(uuid4()),
        "shiftId": "farm",
        "movesLeft": 21,
        "chargesLeft": 0,
        "collected": 3,
        "wet": {"dedicated": False, "target": 2, "remaining": [], "cleared": 2},
    }
    endpoint = "/game/match3/results"
    invalid = client.post(
        endpoint, params=params, json=payload | {"movesLeft": 22, "collected": 0}
    )
    assert invalid.status_code == 422
    response = client.post(endpoint, params=params, json=payload)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["credited"] == 3 and result["warehouse"]["food"]["amount"] == 83
    assert result["drain"] == {
        "dedicated": False,
        "byClearing": 1,
        "byPlan": 0,
        "target": 1,
        "remaining": 0,
    }
    assert not water_keys(load(client, flooded))
    prompt = client.get(f"{endpoint}/{payload['runId']}/question", params=params)
    assert prompt.status_code == 200, prompt.text
    assert result["questionId"] is None
    assert prompt.json()["id"] in {card.id for card in QUESTION_BANK["farm"]}


@pytest.mark.parametrize("shift_id", ["sawmill", "farm", "quarry", "mine", "dig"])
def test_ordinary_shift_uses_its_question_bank_when_island_is_flooded(
    client: TestClient,
    clock: list[int],
    shift_id: ShiftId,
) -> None:
    stored = expanded_world(client, count=1)
    clock[0] += DAY_MS
    flooded = load(client, stored)
    params = {"player_id": str(flooded.playerId)}
    unlock_shift(client, params, shift_id)
    cards = QUESTION_BANK[shift_id]
    excavation_site_id = None
    for index, card in enumerate(cards):
        run_id = UUID(int=len(cards) + index)
        result = client.post(
            "/game/match3/results",
            params=params,
            json={
                "runId": str(run_id),
                "shiftId": shift_id,
                "movesLeft": 10,
                "chargesLeft": 0,
                "collected": 0,
                "excavationSiteId": excavation_site_id,
            },
        )
        assert result.status_code == 200, result.text
        settled = result.json()
        assert settled["questionId"] is None
        if settled["dig"]:
            excavation_site_id = settled["dig"]["siteId"]
        endpoint = f"/game/match3/results/{run_id}/question"
        prompt = client.get(endpoint, params=params)
        assert prompt.status_code == 200, prompt.text
        assert prompt.json()["id"] == card.id
        assert prompt.json()["question"] == card.question
        assert prompt.json()["answers"] == list(card.answers)
        feedback = client.post(
            endpoint,
            params=params,
            json={"questionId": card.id, "answerNumber": card.correctAnswerNumber},
        )
        assert feedback.status_code == 200, feedback.text
        assert feedback.json()["explanation"] == card.explanation
        assert feedback.json()["credited"] == 5
        assert feedback.json()["drainedCells"] == 0


@pytest.mark.parametrize(
    "elapsed,expected",
    [
        (DAY_MS - 1, 0),
        (DAY_MS, 1),
        (2 * DAY_MS - 1, 1),
        (3 * DAY_MS + 1, 3),
        (1000 * DAY_MS, 4),
    ],
)
@pytest.mark.parametrize("path", ["/game/progress", "/game/session"])
def test_offline_days_are_applied_and_persisted_once(
    client: TestClient, clock: list[int], elapsed: int, expected: int, path: str
) -> None:
    stored = expanded_world(client)
    start = {c.key: c for c in new_progress("flood-api").world.cells}
    preview = fog_preview(decode_save(stored.data).progress.world)
    clock[0] += elapsed
    restored = load(client, stored, path)
    assert len(water_keys(restored)) == expected
    assert not (water_keys(restored) & start.keys())
    assert restored.fogPreview == preview
    saved = decode_save(restored.data)
    assert {c.key: c for c in saved.progress.world.cells if c.key in start} == start
    assert len(saved.progress.world.cells) == 29
    assert saved.revision == decode_save(stored.data).revision + int(expected > 0)
    assert (restored.serverSavedAt > stored.serverSavedAt) == (expected > 0)
    assert load(client, restored) == restored
    # Новое приложение/устройство читает уже сохранённую воду.
    with TestClient(client.app) as device:
        assert load(device, restored) == restored
    with Session(get_engine()) as db:
        row = db.get(WorldSave, restored.playerId)
        assert row is not None
        assert row.last_seen_at == clock[0]
        assert row.server_saved_at == restored.serverSavedAt
        assert row.data == saved.model_dump()
        assert {tuple(p) for p in row.protected_cells} == start.keys()


def test_visits_reset_absence_without_accumulating_partial_days(
    client: TestClient, clock: list[int]
) -> None:
    stored = expanded_world(client)
    for _ in range(3):
        clock[0] += DAY_MS - 1
        assert load(client, stored) == stored
    clock[0] += DAY_MS
    restored = load(client, stored)
    assert len(water_keys(restored)) == 1
    clock[0] += DAY_MS
    assert len(water_keys(load(client, restored))) == 2


def test_no_candidates_does_not_bank_floods(
    client: TestClient, clock: list[int]
) -> None:
    stored = expanded_world(client, 0)
    clock[0] += 100 * DAY_MS
    assert load(client, stored) == stored
    cell = stored.fogPreview[0]
    response = client.post(
        "/game/actions",
        params={"player_id": str(stored.playerId)},
        json={
            "action": {"type": "reveal", "position": {"q": cell.q, "r": cell.r}},
            "expectedServerSavedAt": stored.serverSavedAt,
        },
    )
    assert response.status_code == 200
    revealed = StoredSave.model_validate_json(response.text)
    clock[0] += DAY_MS - 1
    assert load(client, revealed) == revealed


@pytest.mark.parametrize("method", ["action", "replace"])
def test_stale_writes_return_and_commit_flooded_world(
    client: TestClient, clock: list[int], method: str
) -> None:
    stored = expanded_world(client)
    clock[0] += 2 * DAY_MS
    params = {"player_id": str(stored.playerId)}
    if method == "action":
        response = client.post(
            "/game/actions",
            params=params,
            json={
                "action": {"type": "completeShift"},
                "expectedServerSavedAt": stored.serverSavedAt,
            },
        )
    else:
        response = client.put(
            "/game/progress",
            params=params,
            json={"data": stored.data, "expectedServerSavedAt": stored.serverSavedAt},
        )
    assert response.status_code == 409, response.text
    current = StoredSave.model_validate_json(json.dumps(response.json()["current"]))
    assert len(water_keys(current)) == 2
    assert load(client, current) == current
    assert decode_save(current.data).progress.completedShifts == 0


def test_client_snapshots_cannot_restore_flooded_land(
    client: TestClient, clock: list[int]
) -> None:
    stored = expanded_world(client)
    clock[0] += DAY_MS
    flooded = load(client, stored)
    params = {"player_id": str(stored.playerId)}
    # Даже актуальная метка не разрешает вернуть устаревшую сушу.
    response = client.put(
        "/game/progress",
        params=params,
        json={"data": stored.data, "expectedServerSavedAt": flooded.serverSavedAt},
    )
    assert response.status_code == 400
    assert load(client, flooded) == flooded
    assert client.put(
        "/game/progress",
        params=params,
        json={"data": flooded.data, "expectedServerSavedAt": flooded.serverSavedAt},
    ).json() == flooded.model_dump(mode="json")
    updated = decode_save(flooded.data)
    updated.progress.completedShifts += 1
    response = client.put(
        "/game/progress",
        params=params,
        json={
            "data": encode_save(updated),
            "expectedServerSavedAt": flooded.serverSavedAt,
        },
    )
    assert response.status_code == 200, response.text
    assert water_keys(StoredSave.model_validate_json(response.text)) == water_keys(
        flooded
    )


def test_concurrent_returns_do_not_flood_twice(
    client: TestClient, clock: list[int]
) -> None:
    stored = expanded_world(client)
    clock[0] += 2 * DAY_MS

    def restore(_: int) -> StoredSave:
        return load(client, stored)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(restore, range(2))
    assert first == second
    assert len(water_keys(first)) == 2


def test_match3_requests_count_as_activity_and_apply_offline_flooding(
    client: TestClient, clock: list[int]
) -> None:
    stored = expanded_world(client)
    params = {"player_id": str(stored.playerId)}
    for _ in range(2):
        clock[0] += DAY_MS - 1
        assert client.get("/game/match3/state", params=params).status_code == 200
    # За это время экономика уже изменила версию сохранения, но не карту.
    current = load(client, stored)
    assert current.serverSavedAt > stored.serverSavedAt
    assert decode_save(current.data).progress == decode_save(stored.data).progress
    clock[0] += 2 * DAY_MS
    response = client.get("/game/match3/state", params=params)
    assert response.status_code == 200, response.text
    restored = load(client, stored)
    assert len(water_keys(restored)) == 2
    assert response.json()["serverSavedAt"] == restored.serverSavedAt


def test_server_metadata_ignores_client_clock_and_survives_clock_rollback(
    client: TestClient, clock: list[int]
) -> None:
    stored = expanded_world(client)
    params = {"player_id": str(stored.playerId)}
    data = decode_save(stored.data)
    data.savedAt = data.serverSavedAt = 999999999999999
    data.progress.completedShifts += 1
    response = client.put(
        "/game/progress",
        params=params,
        json={"data": encode_save(data), "expectedServerSavedAt": stored.serverSavedAt},
    )
    assert response.status_code == 200
    stored = StoredSave.model_validate_json(response.text)
    original_time = clock[0]
    clock[0] -= DAY_MS
    assert load(client, stored) == stored
    with Session(get_engine()) as db:
        row = db.get(WorldSave, UUID(params["player_id"]))
        assert row is not None and row.last_seen_at == original_time
    clock[0] = original_time + DAY_MS
    assert len(water_keys(load(client, stored))) == 1


def test_buildings_excavations_and_saplings_survive_restoration_correctly(
    client: TestClient, clock: list[int]
) -> None:
    stored = expanded_world(client, 3)
    save = decode_save(stored.data)
    start = {c.key for c in new_progress("flood-api").world.cells}
    built, planted, dug = [c for c in save.progress.world.cells if c.key not in start]
    built.type, built.building, built.buildingLevel = "grass", "farm", 2
    planted.type = "grass"
    save.progress.saplings = [
        Sapling(q=planted.q, r=planted.r, plantedAt=clock[0], growthDurationMs=10)
    ]
    data = save.model_dump(mode="json")
    progress = data["progress"]
    progress["excavationSites"] = [{"id": "dig", "q": dug.q, "r": dug.r}]
    progress["activeExcavation"] = {"siteId": "dig", "depth": 3, "paid": True}
    progress["collection"] = [{"id": "item", "siteId": "dig", "foundAt": clock[0]}]
    params = {"player_id": str(stored.playerId)}
    response = client.put(
        "/game/progress",
        params=params,
        json={"data": json.dumps(data), "expectedServerSavedAt": stored.serverSavedAt},
    )
    assert response.status_code == 200, response.text
    changed = StoredSave.model_validate_json(response.text)
    clock[0] += 100 * DAY_MS
    restored = load(client, changed)
    assert water_keys(restored) == {planted.key, dug.key}
    restored_progress = decode_save(restored.data).progress
    assert next(c for c in restored_progress.world.cells if c.key == built.key) == built
    assert not restored_progress.saplings
    assert (
        restored_progress.activeExcavation
        == decode_save(changed.data).progress.activeExcavation
    )
    assert restored_progress.collection == decode_save(changed.data).progress.collection
    assert load(client, restored) == restored
    # reveal не генерирует повторно уже затопленную клетку.
    response = client.post(
        "/game/actions",
        params=params,
        json={
            "action": {"type": "reveal", "position": {"q": dug.q, "r": dug.r}},
            "expectedServerSavedAt": restored.serverSavedAt,
        },
    )
    assert response.json() == restored.model_dump(mode="json")


@pytest.mark.parametrize("schema_version", [1, 2])
@pytest.mark.parametrize("generator_version", [1, 2, 999])
def test_import_starts_server_clock_and_preserves_start_protection(
    client: TestClient, clock: list[int], schema_version: int, generator_version: int
) -> None:
    source = expanded_world(client)
    save = decode_save(source.data)
    save.savedAt = save.serverSavedAt = 0
    save.progress.world.generatorVersion = generator_version
    data = (
        save.model_dump()
        if schema_version == 2
        else {"schemaVersion": 1, "savedAt": 0, **save.progress.model_dump()}
    )
    clock[0] += 100 * DAY_MS
    response = client.post(
        "/game/session",
        params={"player_id": str(uuid4())},
        json={"initialSave": json.dumps(data)},
    )
    assert response.status_code == 200, response.text
    imported = StoredSave.model_validate_json(response.text)
    assert decode_save(imported.data).progress == save.progress
    assert not water_keys(imported)
    clock[0] += 2 * DAY_MS
    assert len(water_keys(load(client, imported))) == (
        2 if generator_version in (1, 2) else 0
    )


@pytest.mark.parametrize("method", ["action", "replace"])
def test_noop_writes_count_as_activity(
    client: TestClient, clock: list[int], method: str
) -> None:
    stored = expanded_world(client)
    params = {"player_id": str(stored.playerId)}
    for _ in range(3):
        clock[0] += DAY_MS - 1
        if method == "action":
            response = client.post(
                "/game/actions",
                params=params,
                json={
                    "action": {"type": "advanceGrowth", "now": 0},
                    "expectedServerSavedAt": stored.serverSavedAt,
                },
            )
        else:
            response = client.put(
                "/game/progress",
                params=params,
                json={
                    "data": stored.data,
                    "expectedServerSavedAt": stored.serverSavedAt,
                },
            )
        assert response.status_code == 200, response.text
        assert response.json() == stored.model_dump(mode="json")
    assert load(client, stored) == stored
