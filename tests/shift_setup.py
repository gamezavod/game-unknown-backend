"""Открываем смены через те же действия, что доступны игроку."""

import json
import time
from typing import Any
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app.island.balance import HOUR_MS
from app.match3.state import ShiftId
from app.world.repository import WorldRepository


def unlock_shift(client: TestClient, params: dict[str, str], shift: ShiftId) -> None:
    if shift in ("sawmill", "farm"):
        return

    def act(**action: Any) -> dict[str, Any]:
        response = client.post(
            "/game/settlement/actions",
            params=params,
            headers={"Idempotency-Key": uuid4().hex},
            json={"expectedServerSavedAt": state["serverSavedAt"], "action": action},
        )
        assert response.status_code == 200, response.text
        return dict(response.json())

    state = client.get("/game/settlement/state", params=params).json()
    if shift == "dig":
        act(type="decide", specialty="archaeologist", decision="accept")
        return
    if shift == "mine":
        # Отсчитываем два часа от загрузки поселения, а не от создания мира.
        now = max(state["serverSavedAt"], int(time.time() * 1000))
        with patch.object(WorldRepository, "now_ms", return_value=now + 2 * HOUR_MS):
            state = client.get("/game/settlement/state", params=params).json()
        assert state["stage"] == "village"
    save = client.get("/game/progress", params=params).json()
    cells = json.loads(save["data"])["progress"]["world"]["cells"]
    cell = next(c for c in cells if c["type"] == "grass" and not c.get("building"))
    state = act(
        type="build", buildingType=shift, position={"q": cell["q"], "r": cell["r"]}
    )
    building = next(b for b in state["buildings"] if b["buildingType"] == shift)
    act(type="workers", buildingId=building["id"], count=1)
