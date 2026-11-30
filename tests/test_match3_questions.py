from collections import Counter

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

URL = "/game/match3/questions"


def test_question_banks_are_available_without_a_game_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.main.get_settings",
        lambda: Settings(
            database_url="postgresql+psycopg://unused/unused_test",
            jwt_secret="unused-question-bank-test-secret",
        ),
    )
    ids: set[str] = set()
    prompts: set[str] = set()
    positions: Counter[int] = Counter()
    with TestClient(create_app()) as client:
        for shift_id in ("sawmill", "farm", "quarry", "mine", "dig"):
            response = client.get(URL, params={"shiftId": shift_id})
            assert response.status_code == 200
            payload = response.json()
            assert payload["shiftId"] == shift_id
            assert len(payload["questions"]) == 10
            for card in payload["questions"]:
                assert card["id"].startswith(f"{shift_id}-")
                assert 0 < len(card["question"]) <= 85
                assert len(card["answers"]) == len(set(card["answers"])) == 3
                assert all(0 < len(answer) <= 14 for answer in card["answers"])
                assert 1 <= card["correctAnswerNumber"] <= 3
                assert card["explanation"]
                ids.add(card["id"])
                prompts.add(card["question"])
                positions[card["correctAnswerNumber"]] += 1

        assert client.get(URL, params={"shiftId": "unknown"}).status_code == 422
        assert client.get(URL).status_code == 422

    assert len(ids) == len(prompts) == 50
    assert positions == {1: 17, 2: 17, 3: 16}
