from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import gamezavod
from app.config import get_settings
from app.db import get_engine
from app.island.rating import score
from app.island.state import Metrics
from app.models import WorldSave


@pytest.fixture
def provider(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []
    first_id = str(uuid4())
    users = {"first": first_id, "second": str(uuid4()), "another-device": first_id}

    def me(url: str, **options: Any) -> httpx.Response:
        assert url == "https://gamezavod.com/api/auth/me"
        assert not options["follow_redirects"]
        token = options["headers"]["Authorization"].removeprefix("Bearer ")
        calls.append(token)
        if token == "timeout":
            raise httpx.ReadTimeout("timeout")
        if token == "invalid":
            return httpx.Response(200, json={"id": 42})
        if token == "unavailable":
            return httpx.Response(503)
        if token == "forbidden":
            return httpx.Response(403)
        if token not in users:
            return httpx.Response(401)
        return httpx.Response(200, json={"id": users[token], "name": "same-name"})

    monkeypatch.setattr(httpx, "get", me)
    monkeypatch.setattr(get_settings(), "game_auth_mode", "gamezavod")
    gamezavod.get_verifier.cache_clear()
    return calls


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_accounts_and_guests_are_separate(
    client: TestClient, provider: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "game_auth_mode", "guest")
    guest = client.post("/game/session", json={}).json()["playerId"]
    monkeypatch.setattr(settings, "game_auth_mode", "gamezavod")
    assert client.get("/game/progress").status_code == 401
    first = client.post("/game/session", json={}, headers=auth("first"))
    assert first.status_code == 200
    assert "set-cookie" not in first.headers
    player = first.json()["playerId"]
    assert player != guest
    spoof = {"player_id": player}
    for path in (
        "/game/progress",
        "/game/match3/state",
        "/game/settlement/state",
        "/game/technologies/state",
        "/game/statistics",
    ):
        assert client.get(path, params=spoof).status_code == 401
        response = client.get(path, params=spoof, headers=auth("second"))
        assert response.status_code == 404
        assert client.get(path, headers=auth("first")).status_code == 200
    other = client.post("/game/session", params=spoof, headers=auth("second"), json={})
    assert other.json()["playerId"] not in (player, guest)
    again = client.get("/game/progress", headers=auth("another-device"))
    assert again.json()["playerId"] == player
    assert set(provider) == {"first", "second", "another-device"}
    monkeypatch.setattr(settings, "game_auth_mode", "guest")
    assert client.get("/game/progress", params=spoof).status_code == 403


def test_progress_follows_account_across_devices(
    client: TestClient, provider: list[str]
) -> None:
    first = client.post("/game/session", headers=auth("first"), json={}).json()
    tile = first["fogPreview"][0]
    command = {
        "expectedServerSavedAt": first["serverSavedAt"],
        "action": {"type": "reveal", "position": {"q": tile["q"], "r": tile["r"]}},
    }
    foreign = client.post(
        "/game/actions",
        headers=auth("second"),
        params={"player_id": first["playerId"]},
        json=command,
    )
    assert foreign.status_code == 404
    changed = client.post("/game/actions", headers=auth("first"), json=command)
    assert changed.status_code == 200
    restored = client.post("/game/session", headers=auth("another-device"), json={})
    assert restored.json()["data"] == changed.json()["data"] != first["data"]


@pytest.mark.parametrize(
    ("token", "status"),
    [
        ("unknown", 401),
        ("forbidden", 403),
        ("timeout", 503),
        ("invalid", 502),
        ("unavailable", 503),
    ],
)
def test_invalid_identity_fails_closed(
    client: TestClient, provider: list[str], token: str, status: int
) -> None:
    response = client.post("/game/session", headers=auth(token), json={})
    assert response.status_code == status
    assert "set-cookie" not in response.headers
    assert provider == [token]


def test_cached_identity_expires(
    client: TestClient, provider: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gamezavod, "monotonic", lambda: 0)
    for _ in range(2):
        client.get("/game/progress", headers=auth("first"))
    assert provider == ["first"]
    monkeypatch.setattr(gamezavod, "monotonic", lambda: 31)
    client.get("/game/progress", headers=auth("first"))
    assert provider == ["first", "first"]


def test_first_login_race(client: TestClient, provider: list[str]) -> None:
    def open_island(token: str) -> str:
        response = client.post("/game/session", json={}, headers=auth(token))
        assert response.status_code == 200
        return str(response.json()["playerId"])

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert len(set(pool.map(open_island, ["first", "another-device"]))) == 1


def test_rating_and_visit_are_read_only(
    client: TestClient, provider: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "game_auth_mode", "guest")
    assert client.post("/game/session", json={}).status_code == 200
    assert client.get("/game/match3/state").status_code == 200
    monkeypatch.setattr(get_settings(), "game_auth_mode", "gamezavod")
    for token in ("first", "second"):
        response = client.post("/game/session", headers=auth(token), json={})
        assert response.status_code == 200
        assert client.get("/game/match3/state", headers=auth(token)).status_code == 200
    board = client.get("/game/rating", headers=auth("first")).json()
    assert board["total"] == 2
    assert [item["rank"] for item in board["entries"]] == [1, 2]
    other = next(item for item in board["entries"] if item != board["own"])
    target = client.get("/game/progress", headers=auth("second")).json()
    target_id = UUID(target["playerId"])
    assert other["id"] != str(target_id)
    with Session(get_engine()) as db:
        row = db.get_one(WorldSave, target_id)
        stamp = row.last_seen_at, row.server_saved_at
    url = "/game/islands/" + other["id"]
    assert client.get(url).status_code == 401
    assert client.get(url, headers=auth("second")).status_code == 404
    visit = client.get(url, headers=auth("first"))
    assert visit.status_code == 200, visit.text
    assert visit.json()["island"] == other
    assert visit.json()["cells"]
    assert set(visit.json()) == {"island", "cells", "floodedCells", "saplings"}
    assert all(
        field not in visit.text for field in ("seed", "playerId", "workers", "stock")
    )
    assert client.post(url, headers=auth("first"), json={}).status_code == 405
    with Session(get_engine()) as db:
        row = db.get_one(WorldSave, target_id)
        assert (row.last_seen_at, row.server_saved_at) == stamp


def test_rating_formula() -> None:
    metrics = Metrics(
        population=25, happiness=75, pollution=0, energyProduced=6, energyUsed=5
    )
    assert score(metrics) == 188
    metrics.pollution = 100
    assert score(metrics) == 94
    metrics.happiness = 0
    assert score(metrics) == 0


def test_rating_pagination_and_own_position(client: TestClient) -> None:
    for _ in range(8):
        player = str(uuid4())
        query = {"player_id": player}
        assert client.post("/game/session", params=query, json={}).status_code == 200
        assert client.get("/game/match3/state", params=query).status_code == 200
    first = client.get("/game/rating", params=query).json()
    second = client.get("/game/rating?page=2&player_id=" + player).json()
    assert first["pages"] == second["pages"] == 2
    assert first["own"] == second["own"]
    entries = first["entries"] + second["entries"]
    assert [e["rank"] for e in entries] == list(range(1, 9))
    assert len({e["id"] for e in entries}) == 8
    assert entries[first["own"]["rank"] - 1] == first["own"]
    assert [e["score"] for e in entries] == sorted(
        (e["score"] for e in entries), reverse=True
    )
