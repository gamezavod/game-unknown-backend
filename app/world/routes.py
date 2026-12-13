from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.gamezavod import current_account
from app.services import AuthError
from app.world.repository import WorldRepository
from app.world.schemas import ActionRequest, OpenWorld, SaveRequest, StoredSave
from app.world.service import WorldError, WorldService

router = APIRouter(prefix="/game", tags=["Мир и прогресс"])
PLAYER_COOKIE = "game_player_id"


def get_world_service(
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> WorldService:
    return WorldService(WorldRepository(db), settings)


Service = Annotated[WorldService, Depends(get_world_service)]
Account = Annotated[str | None, Depends(current_account)]


def resolve_player(
    request: Request,
    account: Account,
    service: Service,
    player_id: Annotated[UUID | None, Query()] = None,
) -> UUID | None:
    if account is not None:
        return service.repo.account_player(account)
    # Только локальный гостевой режим. Даже в нём аккаунтные миры закрыты.
    if player_id is None:
        try:
            player_id = UUID(request.cookies.get(PLAYER_COOKIE, ""))
        except ValueError:
            return uuid4()
    row = service.repo.get(player_id)
    if row is not None and (row.gamezavod_id is not None or row.user_id is not None):
        raise AuthError(403, "Для доступа к острову нужен вход")
    return player_id


ResolvedPlayer = Annotated[UUID | None, Depends(resolve_player)]


def current_player(player: ResolvedPlayer) -> UUID:
    if player is None:
        raise WorldError(404, "Сначала создайте мир")
    return player


Player = Annotated[UUID, Depends(current_player)]


@router.post("/session", response_model=StoredSave)
def open_world(
    body: OpenWorld,
    player: ResolvedPlayer,
    account: Account,
    service: Service,
    response: Response,
) -> StoredSave:
    if account is not None:
        if body.initialSave is not None or body.seed is not None:
            raise WorldError(400, "Мир аккаунта создаёт сервер")
        return service.open(player or uuid4(), body, account)
    assert player is not None
    saved = service.open(player, body)
    response.set_cookie(
        PLAYER_COOKIE,
        str(player),
        max_age=365 * 24 * 3600,
        httponly=True,
        samesite="lax",
        path="/game",
    )
    return saved


@router.get("/progress", response_model=StoredSave)
def load_progress(player: Player, service: Service) -> StoredSave:
    return service.load(player)


@router.put("/progress", response_model=StoredSave)
def save_progress(body: SaveRequest, player: Player, service: Service) -> StoredSave:
    return service.replace(player, body)


@router.post("/actions", response_model=StoredSave)
def world_action(body: ActionRequest, player: Player, service: Service) -> StoredSave:
    return service.action(player, body)
