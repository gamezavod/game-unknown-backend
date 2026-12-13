import json
from typing import Any, cast
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_engine
from app.island.balance import DAY_MS, HOUR_MS
from app.models import Match3ProfileRow
from app.world.generator import neighbors
from app.world.repository import WorldRepository


@pytest.fixture
def island(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> list[int]:
    clock = [1_800_000_000_000]
    monkeypatch.setattr(WorldRepository, "now_ms", lambda _: clock[0])
    response = client.post("/game/session", json={"seed": "island-api-test"})
    assert response.status_code == 200, response.text
    return clock


def settlement(client: TestClient) -> dict[str, Any]:
    response = client.get("/game/settlement/state")
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def command(
    client: TestClient,
    state: dict[str, Any],
    action: dict[str, Any],
    key: str | None = None,
) -> Response:
    response = client.post(
        "/game/settlement/actions",
        json={"expectedServerSavedAt": state["serverSavedAt"], "action": action},
        headers={"Idempotency-Key": key or uuid4().hex},
    )
    return cast(Response, response)


def vacant_grass(client: TestClient) -> list[dict[str, int]]:
    world = json.loads(client.get("/game/progress").json()["data"])["progress"]["world"]
    return [
        {"q": cell["q"], "r": cell["r"]}
        for cell in world["cells"]
        if cell["type"] == "grass" and not cell.get("building")
    ]


def test_construct_move_and_keep_warehouse_in_sync(
    client: TestClient, island: list[int]
) -> None:
    first = settlement(client)
    assert first["metrics"]["population"] == 8
    cells = vacant_grass(client)
    assert len(cells) >= 2
    action = {"type": "build", "buildingType": "warehouse", "position": cells[0]}
    built = command(client, first, action, "warehouse")
    assert built.status_code == 200, built.text
    current = built.json()
    assert current["warehouse"]["wood"] == {"amount": 70, "limit": 400}
    retry = command(client, first, action, "warehouse")
    assert retry.json()["warehouse"] == current["warehouse"]
    assert command(client, first, action).status_code == 409
    building_id = next(
        b["id"] for b in current["buildings"] if b["position"] == cells[0]
    )
    moved = command(
        client,
        retry.json(),
        {"type": "move", "buildingId": building_id, "position": cells[1]},
    )
    assert moved.status_code == 200, moved.text
    assert (
        next(b["position"] for b in moved.json()["buildings"] if b["id"] == building_id)
        == cells[1]
    )
    assert (
        client.get("/game/match3/state").json()["warehouse"]
        == moved.json()["warehouse"]
    )


def test_first_player_has_no_fake_neighbours(
    client: TestClient, island: list[int]
) -> None:
    board = client.get("/game/rating").json()
    assert board["total"] == 1 and board["entries"] == [board["own"]]
    assert board["own"]["rank"] == 1 and board["own"]["population"] == 8
    assert client.get("/game/islands/" + board["own"]["id"]).status_code == 404


def test_building_shows_actual_shift_moves(
    client: TestClient, island: list[int]
) -> None:
    state = settlement(client)
    assert state["nextPopulation"] == 10
    assert state["nextHappiness"] is None and state["nextPollution"] is None
    mill = next(b for b in state["buildings"] if b["buildingType"] == "lumbermill")
    action = {"type": "workers", "buildingId": mill["id"], "count": 1}
    changed = command(client, state, action)
    assert changed.status_code == 200
    card = next(b for b in changed.json()["buildings"] if b["id"] == mill["id"])
    shifts = client.get("/game/match3/state", params={"building_id": mill["id"]})
    brief = next(s for s in shifts.json()["shifts"] if s["shiftId"] == "sawmill")
    run = client.post(
        "/game/match3/runs", json={"shiftId": "sawmill", "buildingId": mill["id"]}
    )
    assert card["shiftMoves"] == brief["moves"] == run.json()["movesLeft"] == 19


def test_only_mature_nearby_forest_adds_moves(
    client: TestClient, island: list[int]
) -> None:
    def mill() -> dict[str, Any]:
        return next(
            b
            for b in settlement(client)["buildings"]
            if b["buildingType"] == "lumbermill"
        )

    def change(kind: str, position: dict[str, int]) -> dict[str, Any]:
        saved = client.get("/game/progress").json()
        response = client.post(
            "/game/actions",
            json={
                "expectedServerSavedAt": saved["serverSavedAt"],
                "action": {"type": kind, "position": position},
            },
        )
        assert response.status_code == 200, response.text
        return cast(dict[str, Any], json.loads(response.json()["data"])["progress"])

    initial = mill()
    center = initial["position"]
    adjacent = neighbors((center["q"], center["r"]))
    saved = client.get("/game/progress").json()
    cells = json.loads(saved["data"])["progress"]["world"]["cells"]
    forests = [
        {"q": c["q"], "r": c["r"]}
        for c in cells
        if c["type"] == "forest" and (c["q"], c["r"]) in adjacent
    ]
    assert forests
    for position in forests:
        change("chopForest", position)
    assert mill()["shiftMoves"] == initial["shiftMoves"] - 2
    planted = change("plantForest", forests[0])
    assert mill()["shiftMoves"] == initial["shiftMoves"] - 2
    island[0] += planted["saplings"][0]["growthDurationMs"] + 1
    assert mill()["shiftMoves"] == initial["shiftMoves"]


def test_settlement_workers_and_active_building_shift(
    client: TestClient, island: list[int]
) -> None:
    state = settlement(client)
    mill = next(b for b in state["buildings"] if b["buildingType"] == "lumbermill")
    run = client.post(
        "/game/match3/runs", json={"shiftId": "sawmill", "buildingId": mill["id"]}
    )
    assert run.status_code == 201, run.text
    assert run.json()["buildingId"] == mill["id"]
    state = settlement(client)
    update = command(
        client, state, {"type": "workers", "buildingId": mill["id"], "count": 0}
    )
    assert update.status_code == 200, update.text
    run_data = run.json()
    saved = client.post(
        "/game/match3/results",
        json={
            "runId": run_data["runId"],
            "shiftId": "sawmill",
            "movesLeft": run_data["movesLeft"],
            "chargesLeft": run_data["chargesLeft"],
            "collected": 0,
            "legacyRevision": run_data["revision"],
        },
    )
    assert saved.status_code == 200, saved.text
    available = client.get(
        "/game/match3/state", params={"building_id": mill["id"]}
    ).json()["shifts"]
    assert (
        next(
            item["assignedWorkers"]
            for item in available
            if item["shiftId"] == "sawmill"
        )
        == 0
    )
    denied = client.post(
        "/game/match3/runs", json={"shiftId": "sawmill", "buildingId": mill["id"]}
    )
    assert denied.json()["code"] == "no_workers"


def test_research_uses_warehouse_and_accelerates_once(
    client: TestClient, island: list[int]
) -> None:
    initial = client.get("/game/technologies/state").json()

    def start(topic: str, version: int, key: str) -> Response:
        response = client.post(
            f"/game/technologies/{topic}/start",
            json={"expectedServerSavedAt": version},
            headers={"Idempotency-Key": key},
        )
        return cast(Response, response)

    assert (
        start("wind", initial["serverSavedAt"], "no-iron").json()["code"]
        == "insufficient_resources"
    )
    assert (
        start("solar", initial["serverSavedAt"], "too-early").json()["code"]
        == "previous_required"
    )
    with Session(get_engine()) as db:
        row = db.scalar(select(Match3ProfileRow))
        assert row is not None
        stock = dict(cast(dict[str, int], row.data["stock"]))
        stock["iron"] = 20
        row.data = {**row.data, "stock": stock}
        db.commit()
    started = start("wind", initial["serverSavedAt"], "start-wind")
    assert started.status_code == 200, started.text
    info = started.json()
    assert info["warehouse"]["iron"]["amount"] == 15
    assert (
        start("wind", initial["serverSavedAt"], "start-wind").json()["warehouse"]
        == info["warehouse"]
    )
    path = "/game/technologies/wind/question"
    question = client.get(path).json()
    assert set(question) == {"questionId", "question", "answers"}

    def answer(option: int, key: str, version: int) -> Response:
        response = client.post(
            path,
            json={
                "expectedServerSavedAt": version,
                "questionId": question["questionId"],
                "answerNumber": option,
            },
            headers={"Idempotency-Key": key},
        )
        return cast(Response, response)

    wrong = answer(1, "wrong", info["serverSavedAt"])
    assert wrong.status_code == 200, wrong.text
    assert not wrong.json()["correct"]
    right = answer(2, "correct", info["serverSavedAt"])
    assert right.status_code == 200, right.text
    current = right.json()["state"]
    wind = next(item for item in current["technologies"] if item["id"] == "wind")
    assert wind["finishesAt"] == island[0] + 600_000
    assert answer(2, "correct", info["serverSavedAt"]).json()["correct"]
    assert answer(2, "another", current["serverSavedAt"]).status_code == 409
    island[0] += 600_000
    view = client.get("/game/technologies/state").json()
    assert (
        next(t["status"] for t in view["technologies"] if t["id"] == "wind") == "done"
    )
    assert (
        next(
            p["reason"]
            for p in settlement(client)["catalog"]
            if p["buildingType"] == "wind"
        )
        is None
    )


def test_statistics_records_server_days_and_does_not_duplicate(
    client: TestClient, island: list[int]
) -> None:
    assert client.get("/game/statistics").json()["days"] == []
    island[0] += DAY_MS
    first = client.get("/game/statistics").json()
    assert first["currentDay"] == 2
    assert [entry["day"] for entry in first["days"]] == [1]
    assert client.get("/game/statistics").json() == first
    assert settlement(client)["metrics"] == first["current"]
    island[0] += 12 * DAY_MS + HOUR_MS
    later = client.get("/game/statistics").json()
    assert later["currentDay"] == 14
    assert [entry["day"] for entry in later["days"]] == [13]


def test_accounts_keep_distinct_settlement_progress(
    client: TestClient, island: list[int]
) -> None:
    original = settlement(client)
    new_id = str(uuid4())
    query = {"player_id": new_id}
    response = client.post("/game/session", params=query, json={"seed": "other-island"})
    assert response.status_code == 200, response.text
    foreign = client.get("/game/settlement/state", params=query).json()
    assert {b["id"] for b in original["buildings"]}.isdisjoint(
        b["id"] for b in foreign["buildings"]
    )
