from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.island.rating import RatingPage, Visit, rating, visit
from app.island.service import (
    AnswerView,
    IslandService,
    QuestionView,
    SettlementView,
    StatisticsView,
    TechnologiesView,
)
from app.island.state import (
    ReadEvent,
    ResearchAnswer,
    SettlementCommand,
    TechnologyId,
    VersionCommand,
)
from app.match3.routes import Service as Shifts
from app.world.routes import Player

router = APIRouter(prefix="/game", tags=["Поселение, технологии и статистика"])


def get_service(shifts: Shifts) -> IslandService:
    return IslandService(shifts)


Service = Annotated[IslandService, Depends(get_service)]
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=100)]


@router.get("/settlement/state")
def settlement(player: Player, service: Service) -> SettlementView:
    return service.settlement(player)


@router.post("/settlement/actions")
def settlement_command(
    player: Player, service: Service, body: SettlementCommand, key: Key
) -> SettlementView:
    return service.settlement_command(player, body, key)


@router.get("/technologies/state")
def technologies(player: Player, service: Service) -> TechnologiesView:
    return service.technologies(player)


@router.post("/technologies/{technology}/start")
def start(
    player: Player,
    service: Service,
    technology: TechnologyId,
    body: VersionCommand,
    key: Key,
) -> TechnologiesView:
    return service.start_research(player, technology, body.expectedServerSavedAt, key)


@router.get("/technologies/{technology}/question")
def question(
    player: Player, service: Service, technology: TechnologyId
) -> QuestionView:
    return service.question(player, technology)


@router.post("/technologies/{technology}/question")
def answer(
    player: Player,
    service: Service,
    technology: TechnologyId,
    body: ResearchAnswer,
    key: Key,
) -> AnswerView:
    return service.answer(player, technology, body, key)


@router.get("/statistics")
def statistics(player: Player, service: Service) -> StatisticsView:
    return service.statistics(player)


@router.post("/statistics/read")
def statistics_read(
    player: Player, service: Service, body: ReadEvent
) -> StatisticsView:
    return service.statistics(player, body.day)


@router.get("/rating")
def island_rating(
    player: Player,
    service: Service,
    page: Annotated[int, Query(ge=1, le=1000000)] = 1,
) -> RatingPage:
    ctx, _ = service.context(player)
    result = rating(service.shifts.repo.db, ctx.world_row, page)
    service.commit(ctx)
    return result


@router.get("/islands/{public_id}")
def visit_island(public_id: UUID, player: Player, service: Service) -> Visit:
    return visit(
        service.shifts.repo.db,
        player,
        public_id,
        guest=service.shifts.settings.game_auth_mode == "guest",
    )
