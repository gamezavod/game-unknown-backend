from collections import Counter

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter

from app.config import get_settings
from app.db import get_db
from app.facts.schemas import FactResponse
from app.main import create_app


def test_public_facts_cover_all_topics(client: TestClient) -> None:
    response = client.get("/facts")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert "set-cookie" not in response.headers
    data = response.json()
    assert isinstance(data, list)
    assert all(set(item) == {"topic", "text"} for item in data)
    facts = TypeAdapter(list[FactResponse]).validate_json(response.text)
    assert Counter(fact.topic for fact in facts) == {
        "Мир игры": 10,
        "Математика": 10,
        "Русский язык": 10,
    }
    assert all(fact.text == fact.text.strip() and fact.text for fact in facts)
    assert len({fact.text for fact in facts}) == len(facts)


def test_facts_are_stable_and_independent_of_player(client: TestClient) -> None:
    initial = client.get("/facts").json()
    client.cookies.set("game_player_id", "not-a-player-id")
    response = client.get("/facts", headers={"Authorization": "Bearer invalid"})
    assert response.status_code == 200
    assert response.json() == initial
    assert client.get("/facts").json() == initial


def test_facts_openapi_response_schema(client: TestClient) -> None:
    response = client.get("/openapi.json")
    assert response.status_code == 200
    spec = response.json()
    operation = spec["paths"]["/facts"]["get"]
    assert not operation.get("security")
    assert not operation.get("parameters")
    assert "requestBody" not in operation
    schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
    assert schema["type"] == "array"
    assert schema["items"]["$ref"] == "#/components/schemas/FactResponse"
    item = spec["components"]["schemas"]["FactResponse"]
    assert set(item["required"]) == {"topic", "text"}
    assert set(item["properties"]["topic"]["enum"]) == {
        "Мир игры",
        "Математика",
        "Русский язык",
    }
    assert item["properties"]["text"]["type"] == "string"


def test_facts_do_not_require_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+psycopg://unused:unused@127.0.0.1:1/unused_test"
    )
    monkeypatch.setenv(
        "JWT_SECRET", "facts-only-public-test-key-never-use-in-production"
    )
    get_settings.cache_clear()

    def unexpected_database_access() -> None:
        pytest.fail("GET /facts must not access the database")

    try:
        app = create_app()
        app.dependency_overrides[get_db] = unexpected_database_access
        with TestClient(app) as client:
            response = client.get("/facts")
            assert response.status_code == 200
            assert len(response.json()) == 30
    finally:
        get_settings.cache_clear()
