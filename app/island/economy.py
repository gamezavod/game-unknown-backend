from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import uuid4

from app.island.balance import DAY_MS, HOUR_MS, PLANS, SPECIALTIES, STAGES, TOPICS
from app.island.state import (
    Applicant,
    BuildingState,
    IslandEvent,
    IslandState,
    Metrics,
    Observation,
    Stage,
    TechnologyId,
)
from app.world.generator import neighbors
from app.world.state import Model, Position, StructureType, World

if TYPE_CHECKING:
    from app.match3.state import Profile, ResourceId, ShiftId


class Supply(Model):
    production: int
    consumption: int
    capacity: int


def buildings_of(state: IslandState, kind: StructureType) -> list[BuildingState]:
    return [b for b in state.buildings.values() if b.buildingType == kind]


def initialize(world: World, profile: Profile, now: int) -> IslandState:
    state = IslandState(startedAt=now, advancedAt=now)
    settlers = 8
    for cell in sorted(world.cells, key=lambda cell: cell.key):
        kind = cell.structureType or cell.building
        if kind is not None:
            plan = PLANS[kind]
            residents = min(settlers, plan.homes)
            settlers -= residents
            # У нового острова работают только стартовые лесопилка и ферма.
            workers = 2 if kind in ("lumbermill", "farm") else 0
            state.buildings[str(uuid4())] = BuildingState(
                buildingType=kind,
                position=Position(q=cell.q, r=cell.r),
                residents=residents,
                workers=min(plan.jobs, workers),
            )
    available = sum(b.residents for b in state.buildings.values())
    for b in state.buildings.values():
        b.workers = min(available, b.workers)
        available -= b.workers
    profile.island = state
    return state


def accepted(state: IslandState, name: str) -> bool:
    return any(
        key == name and value.status == "accepted"
        for key, value in state.applications.items()
    )


def water(state: IslandState) -> int:
    return sum(b.workers * 12 for b in buildings_of(state, "waterworks"))


def supply(state: IslandState, world: World, now: int) -> Supply:
    hour = (now - state.startedAt) // HOUR_MS % 24
    land = {c.key: c for c in world.cells}
    wind = 0
    for b in buildings_of(state, "wind"):
        q, r = b.position.key
        exposed = any(
            pos[1] > 3 or (pos in land and land[pos].type == "coast")
            for pos in neighbors((q, r))
        )
        wind += 5 + 2 * exposed
    daylight = 6 <= hour < 18
    production = (
        6 * len(buildings_of(state, "townHall"))
        + wind
        + 16 * len(buildings_of(state, "coal"))
        + 20 * len(buildings_of(state, "hydro"))
        + 8 * len(buildings_of(state, "solar")) * daylight
    )
    consumption = sum(
        b.workers + ((b.residents + 3) // 4) for b in state.buildings.values()
    )
    return Supply(
        production=production,
        consumption=consumption,
        capacity=16 * len(buildings_of(state, "battery")),
    )


def measurements(
    state: IslandState, profile: Profile, world: World, now: int
) -> Metrics:
    population = sum(b.residents for b in state.buildings.values())
    power = supply(state, world, now)
    energy_ok = power.production + state.charge >= power.consumption
    forests = sum(c.type == "forest" for c in world.cells)
    polluting = 15 * len(buildings_of(state, "coal")) + 4 * len(
        buildings_of(state, "mine")
    )
    cleaning = len(buildings_of(state, "park")) * 4 + forests // 2
    if energy_ok:
        cleaning += 4 * sum(b.workers for b in buildings_of(state, "recycling"))
    pollution = min(100, max(0, polluting + population // 5 - cleaning))
    happiness = 82 + 4 * len(buildings_of(state, "park")) - pollution
    if profile.stock.food == 0:
        happiness -= 20
    if population >= 10 and water(state) < population:
        happiness -= 12
    if not energy_ok:
        happiness -= 12
    return Metrics(
        population=population,
        energyProduced=power.production,
        energyUsed=power.consumption,
        pollution=pollution,
        happiness=max(0, min(100, happiness)),
    )


def stage_for(metrics: Metrics) -> Stage:
    return next(
        stage
        for stage, residents, happy, pollution in reversed(STAGES)
        if metrics.population >= residents
        and metrics.happiness >= happy
        and metrics.pollution <= pollution
    )


def topic_status(
    state: IslandState, stage: Stage, topic: TechnologyId, now: int
) -> str:
    if topic == "forest":
        return "done"
    research = state.researches.get(topic)
    if research:
        if research.finishesAt <= now:
            return "done"
        return "fast" if research.acceleratedAt is not None else "running"
    if topic == "hydro" and stage not in ("city", "ecoCity"):
        return "locked"
    previous = TOPICS[topic].previous
    if previous and topic_status(state, stage, previous, now) != "done":
        return "locked"
    return "ready"


def update_applications(state: IslandState, world: World, now: int) -> None:
    special = {
        "archaeologist": len(world.cells) > 0,
        "agronomist": len(buildings_of(state, "farm")) >= 2,
        "architect": len(state.buildings) >= 7,
    }
    for name in SPECIALTIES:
        existing = state.applications.get(name)
        if special[name] and (
            existing is None
            or existing.status == "refused"
            and existing.availableAt <= now
        ):
            state.applications[name] = Applicant()


def preferred_building(
    state: IslandState, shift: ShiftId
) -> tuple[str, BuildingState] | None:
    return min(
        (
            (key, b)
            for key, b in state.buildings.items()
            if PLANS[b.buildingType].shift == shift
        ),
        key=lambda item: (-item[1].workers, item[0]),
        default=None,
    )


def forest_bonus(world: World, building: BuildingState) -> int:
    adjacent = set(neighbors(building.position.key))
    return (
        2 if any(c.key in adjacent and c.type == "forest" for c in world.cells) else 0
    )


def refresh(profile: Profile, world: World, state: IslandState, now: int) -> None:
    metrics = measurements(state, profile, world, now)
    energy_ok = metrics.energyProduced + state.charge >= metrics.energyUsed
    for shift in profile.workers:
        chosen = preferred_building(state, shift)
        profile.workers[shift] = chosen[1].workers if chosen else 0
        profile.energy[shift] = energy_ok
    mill = preferred_building(state, "sawmill")
    profile.forestMoves = forest_bonus(world, mill[1]) if mill else 0
    profile.happinessMoves = 2 if metrics.happiness >= 75 else 0
    update_applications(state, world, now)


def advance_hour(profile: Profile, world: World, state: IslandState, at: int) -> None:
    power = supply(state, world, at)
    balance = state.charge + power.production - power.consumption
    powered = balance >= 0
    state.charge = min(power.capacity, max(0, balance))
    produced: dict[ResourceId, int] = {"wood": 0, "food": 0, "stone": 0, "iron": 0}
    mapping: dict[ShiftId, ResourceId] = {
        "sawmill": "wood",
        "farm": "food",
        "quarry": "stone",
        "mine": "iron",
    }
    for b in state.buildings.values():
        shift = PLANS[b.buildingType].shift
        if shift in mapping:
            produced[mapping[shift]] += b.workers * (2 if powered else 1)
    for resource, amount in produced.items():
        stock = profile.stock.amount(resource)
        profile.stock.put(
            resource, min(profile.limits.amount(resource), stock + amount)
        )
    metrics = measurements(state, profile, world, at)
    food = profile.stock.food - (metrics.population + 9) // 10
    if (
        food > 0
        and metrics.happiness >= 45
        and (metrics.population < 10 or water(state) >= metrics.population)
    ):
        home = next(
            (
                b
                for b in buildings_of(state, "home")
                if b.moveIn and b.residents < PLANS["home"].homes
            ),
            None,
        )
        if home:
            home.residents += 1
            food -= 1
            state.pendingEvent = IslandEvent(
                code="arrival", text="На остров приехал новый житель."
            )
    profile.stock.food = max(0, food)


def observe(
    state: IslandState, profile: Profile, world: World, day: int, at: int
) -> None:
    previous = state.observations[-1].metrics if state.observations else None
    metrics = measurements(state, profile, world, at)
    event = state.pendingEvent
    if previous is not None:
        alert = None
        if metrics.pollution - previous.pollution >= 5:
            alert = IslandEvent(code="pollution_increased", text="Загрязнение выросло.")
        elif metrics.energyProduced - metrics.energyUsed < min(
            0, previous.energyProduced - previous.energyUsed
        ):
            alert = IslandEvent(
                code="energy_shortage", text="Острову не хватает энергии."
            )
        elif previous.happiness - metrics.happiness >= 5:
            alert = IslandEvent(
                code="happiness_decreased", text="Счастье жителей снизилось."
            )
        if alert:
            event = alert
            state.unreadDay = day
    state.observations.append(Observation(day=day, metrics=metrics, event=event))
    state.pendingEvent = None


def refresh_time(profile: Profile, world: World, now: int) -> None:
    state = profile.island
    if state is None:
        return
    hours = max(0, now - state.advancedAt) // HOUR_MS
    for step in range(max(1, hours - 7), hours + 1):
        at = state.advancedAt + step * HOUR_MS
        advance_hour(profile, world, state, at)
        if (at - state.startedAt) % DAY_MS == 0:
            observe(state, profile, world, (at - state.startedAt) // DAY_MS, at)
    state.advancedAt += hours * HOUR_MS
    first_day = max(1, (now - state.startedAt) // DAY_MS - 6)
    state.observations = [row for row in state.observations if row.day >= first_day]
    if state.unreadDay is not None and state.unreadDay < first_day:
        state.unreadDay = None
    refresh(profile, world, state, now)
