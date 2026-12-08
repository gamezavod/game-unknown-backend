from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.match3.questions import (
    QUESTION_BANK,
    AnswerResponse,
    QuestionAnswer,
    QuestionsResponse,
    ResultQuestion,
)
from app.match3.repository import Match3Repository
from app.match3.service import Match3Service
from app.match3.state import (
    ClientResultRequest,
    FinishRequest,
    FinishResponse,
    HintResponse,
    LightningRequest,
    LightningResponse,
    MoveRequest,
    MoveResponse,
    PauseRequest,
    RunView,
    ShiftId,
    StartRequest,
    StateResponse,
)
from app.world.routes import Player

router = APIRouter(prefix="/game/match3", tags=["Рабочие смены match-3"])


def get_service(
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Match3Service:
    return Match3Service(Match3Repository(db), settings)


Service = Annotated[Match3Service, Depends(get_service)]
Key = Annotated[
    str | None, Header(alias="Idempotency-Key", min_length=1, max_length=128)
]


@router.get("/state", response_model=StateResponse)
def state(
    player: Player,
    service: Service,
    building_id: Annotated[str | None, Query(max_length=36)] = None,
) -> StateResponse:
    return service.state(player, building_id)


@router.get("/questions", response_model=QuestionsResponse, summary="Вопросы смены")
def questions(
    shift_id: Annotated[ShiftId, Query(alias="shiftId")],
) -> QuestionsResponse:
    return QuestionsResponse(shiftId=shift_id, questions=QUESTION_BANK[shift_id])


@router.post("/pause", response_model=RunView)
def pause(body: PauseRequest, player: Player, service: Service) -> RunView:
    return service.pause_client_run(player, body)


@router.post("/results", response_model=FinishResponse)
def save_result(
    body: ClientResultRequest, player: Player, service: Service
) -> FinishResponse:
    return service.save_client_result(player, body)


@router.get("/results/{run_id}/question", response_model=ResultQuestion)
def result_question(run_id: UUID, player: Player, service: Service) -> ResultQuestion:
    return service.result_question(player, run_id)


@router.post("/results/{run_id}/question", response_model=AnswerResponse)
def answer_question(
    run_id: UUID, body: QuestionAnswer, player: Player, service: Service
) -> AnswerResponse:
    return service.answer_question(player, run_id, body)


@router.post("/runs", response_model=RunView, status_code=201)
def start(
    body: StartRequest, player: Player, service: Service, key: Key = None
) -> RunView:
    return service.start(player, body.shiftId, key, body.target, body.buildingId)


@router.post("/runs/{run_id}/moves", response_model=MoveResponse)
def move(
    run_id: UUID, body: MoveRequest, player: Player, service: Service, key: Key = None
) -> MoveResponse:
    return service.play(player, run_id, body, key)


@router.get("/runs/{run_id}/hint", response_model=HintResponse)
def hint(run_id: UUID, player: Player, service: Service) -> HintResponse:
    return service.hint(player, run_id)


@router.post("/runs/{run_id}/lightning", response_model=LightningResponse)
def lightning(
    run_id: UUID,
    body: LightningRequest,
    player: Player,
    service: Service,
    key: Key = None,
) -> LightningResponse:
    return service.strike(player, run_id, body.row, body.expectedRevision, key)


@router.post("/runs/{run_id}/finish", response_model=FinishResponse)
def finish(
    run_id: UUID,
    player: Player,
    service: Service,
    body: FinishRequest | None = None,
    key: Key = None,
) -> FinishResponse:
    return service.finish(player, run_id, body.expectedRevision if body else None, key)
