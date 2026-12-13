"""Публичная карточка обновляется в транзакции владельца острова."""

from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql import Subquery

from app.island.balance import DAY_MS
from app.island.economy import initialize, measurements
from app.island.state import Metrics
from app.models import WorldSave
from app.world.service import WorldError
from app.world.state import Cell, Model, Position, SaveDataError, World, decode_save

if TYPE_CHECKING:
    from app.match3.state import Profile

PAGE_SIZE = 6
ISLAND_COLORS = (
    "Фонарный",
    "Тихий",
    "Янтарный",
    "Лунный",
    "Зелёный",
    "Медовый",
    "Сосновый",
    "Алый",
    "Синий",
    "Дальний",
    "Морской",
    "Снежный",
)
ISLAND_PLACES = ("мыс", "берег", "остров", "риф", "утёс", "порт", "залив", "маяк")
ADJECTIVES = (
    "Смелый",
    "Ловкий",
    "Быстрый",
    "Мудрый",
    "Добрый",
    "Верный",
    "Тихий",
    "Весёлый",
)
ANIMALS = (
    "Пеликан",
    "Лис",
    "Кит",
    "Енот",
    "Барс",
    "Бобр",
    "Морж",
    "Сокол",
    "Ёж",
    "Дельфин",
)


class RatingEntry(Model):
    id: UUID
    name: str
    player: str
    rank: int
    score: int
    population: int
    happiness: int
    buildings: int
    day: int


class RatingPage(Model):
    entries: list[RatingEntry]
    own: RatingEntry
    total: int
    page: int
    pages: int


class Visit(Model):
    island: RatingEntry
    cells: list[Cell]
    floodedCells: list[Cell]
    saplings: list[Position]


def score(metrics: Metrics) -> int:
    # Население × счастье / 100 × (1 − загрязнение / 200) × 10.
    value = metrics.population * metrics.happiness * (200 - metrics.pollution)
    return (value + 1000) // 2000


def publish(row: WorldSave, profile: "Profile", world: World) -> None:
    now = row.last_seen_at
    state = profile.island
    if state is None:
        # До первого открытия поселения используем стартовую рассадку жителей.
        state = initialize(world, profile.model_copy(), now)
    metrics = measurements(state, profile, world, now)
    if row.public_id is None:
        row.public_id = uuid4()
    row.island_score = score(metrics)
    row.island_card = {
        "population": metrics.population,
        "happiness": metrics.happiness,
        "buildings": len(state.buildings),
        "day": (now - state.startedAt) // DAY_MS + 1,
    }


def entry(
    public_id: UUID, position: int, points: int, card: dict[str, int]
) -> RatingEntry:
    number = public_id.int
    color = ISLAND_COLORS[number % len(ISLAND_COLORS)]
    number //= len(ISLAND_COLORS)
    name = f"{color} {ISLAND_PLACES[number % len(ISLAND_PLACES)]}"
    number //= len(ISLAND_PLACES)
    adjective = ADJECTIVES[number % len(ADJECTIVES)]
    animal = ANIMALS[(number // len(ADJECTIVES)) % len(ANIMALS)]
    return RatingEntry(
        id=public_id,
        name=name,
        player=f"{adjective} {animal}",
        rank=position,
        score=points,
        **card,
    )


def ranked_islands(guest: bool) -> Subquery:
    # В выдаче только карточки. Не загружаем большие JSON-снимки миров.
    source = WorldSave
    audience = (
        source.gamezavod_id.is_not(None) if not guest else source.gamezavod_id.is_(None)
    )
    return (
        select(
            source.public_id,
            source.island_score,
            source.island_card,
            func.row_number()
            .over(order_by=(source.island_score.desc(), source.public_id))
            .label("place"),
            func.count().over().label("total"),
        )
        .where(source.public_id.is_not(None), audience)
        .subquery()
    )


def rating(db: Session, owner: WorldSave, page: int) -> RatingPage:
    ranked = ranked_islands(owner.gamezavod_id is None)
    first = (page - 1) * PAGE_SIZE + 1
    rows = db.execute(
        select(ranked)
        .where(
            or_(
                ranked.c.public_id == owner.public_id,
                ranked.c.place.between(first, first + PAGE_SIZE - 1),
            )
        )
        .order_by(ranked.c.place)
    ).all()
    own = None
    entries: list[RatingEntry] = []
    for row in rows:
        item = entry(row.public_id, row.place, row.island_score, row.island_card)
        if row.public_id == owner.public_id:
            own = item
        if first <= row.place < first + PAGE_SIZE:
            entries.append(item)
    if own is None:
        raise WorldError(404, "Остров ещё не появился в рейтинге")
    total = rows[0].total
    pages = (total + PAGE_SIZE - 1) // PAGE_SIZE
    return RatingPage(entries=entries, own=own, total=total, page=page, pages=pages)


def visit(db: Session, viewer: UUID, public_id: UUID, *, guest: bool) -> Visit:
    source = WorldSave
    ranked = ranked_islands(guest)
    result = db.execute(
        select(source, ranked.c.place)
        .join(ranked, source.public_id == ranked.c.public_id)
        .where(source.public_id == public_id, source.player_id != viewer)
    ).one_or_none()
    if result is None:
        raise WorldError(404, "Остров недоступен для визита")
    row, place = result[0], result[1]
    assert row.island_score is not None and row.island_card is not None
    # Читаем снимок напрямую. Визит не должен засчитываться как вход владельца.
    try:
        progress = decode_save(row.data).progress
    except SaveDataError:
        raise WorldError(422, "Не удалось открыть карту острова") from None
    return Visit(
        island=entry(public_id, place, row.island_score, row.island_card),
        cells=progress.world.cells,
        floodedCells=progress.floodedCells,
        saplings=[Position(q=s.q, r=s.r) for s in progress.saplings],
    )
