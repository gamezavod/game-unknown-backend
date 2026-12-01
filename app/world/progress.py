"""Изменения мира выполняются сервером. Экономика и механика раскопок не добавляются."""

import secrets
from typing import Any

from .generator import (
    CONFIG,
    GENERATOR_V2,
    distance,
    generate_cell,
    generate_unopened_cell,
    generate_world,
    neighbors,
)
from .state import FLOODABLE_TERRAIN, GameProgress, Position, Sapling, World

DAY_MS = 24 * 60 * 60 * 1000


def protected_cells(world: World) -> list[list[int]]:
    # v1 открывал весь диск радиуса 3, v2 — только его сушу. Для неизвестных
    # генераторов нельзя восстановить старт: защищаем существующие клетки.
    radius = {1: 3, GENERATOR_V2: CONFIG.start_radius}.get(world.generatorVersion)
    return [
        [c.q, c.r] for c in world.cells if radius is None or distance(c.key) <= radius
    ]


def flood_island(
    progress: GameProgress, protected: set[tuple[int, int]], days: int
) -> GameProgress:
    if days <= 0:
        return progress
    candidates = [
        cell.key
        for cell in progress.world.cells
        if cell.key not in protected
        and cell.state == "visible"
        and cell.type in FLOODABLE_TERRAIN
        and cell.building is None
    ]
    count = min(days, len(candidates))
    if count == 0:
        return progress
    flooded = set(secrets.SystemRandom().sample(candidates, count))
    result = progress.model_copy(deep=True)
    for cell in result.world.cells:
        if cell.key in flooded:
            result.floodedCells.append(cell.model_copy())
            cell.type, cell.height = "water", 0.04
    result.saplings = [s for s in result.saplings if s.key not in flooded]
    return result


def recover_flooded_cells(
    progress: GameProgress, protected: set[tuple[int, int]]
) -> GameProgress:
    """Для старых подтоплений v2 используем рельеф из генератора острова."""
    if progress.floodedCells or progress.world.generatorVersion != GENERATOR_V2:
        return progress
    recovered = []
    for cell in progress.world.cells:
        if cell.type != "water" or cell.key in protected:
            continue
        try:
            original = generate_unopened_cell(progress.world, cell.key)
        except ValueError:
            continue
        if original.type in FLOODABLE_TERRAIN:
            recovered.append(original)
    if not recovered:
        return progress
    return progress.model_copy(update={"floodedCells": recovered})


def drain_island(progress: GameProgress, count: int) -> int:
    selected = progress.floodedCells[:count]
    if not selected:
        return 0
    originals = {cell.key: cell for cell in selected}
    progress.world.cells = [
        originals.get(cell.key, cell) for cell in progress.world.cells
    ]
    del progress.floodedCells[: len(selected)]
    return len(selected)


def new_progress(seed: str) -> GameProgress:
    return GameProgress(
        world=generate_world(seed),
        saplings=[],
        excavationSites=[],
        activeExcavation=None,
        collection=[],
        completedShifts=0,
    )


def advance_growth(progress: GameProgress, now: int) -> GameProgress:
    ready = {
        s.key for s in progress.saplings if now >= s.plantedAt + s.growthDurationMs
    }
    if not ready:
        return progress
    result = progress.model_copy(deep=True)
    result.saplings = [s for s in result.saplings if s.key not in ready]
    for cell in result.world.cells:
        if cell.key in ready:
            cell.type = "forest"
    return result


def apply_action(
    progress: GameProgress,
    action: dict[str, Any],
    now: int,
    growth_duration_ms: int = 60_000,
) -> GameProgress:
    kind = action["type"]
    if kind == "advanceGrowth":
        return advance_growth(progress, now)
    if kind == "completeShift":
        result = advance_growth(progress, now).model_copy(deep=True)
        result.completedShifts += 1
        return result
    p = Position.model_validate(action["position"]).key
    cell = next((cell for cell in progress.world.cells if cell.key == p), None)
    if kind == "reveal":
        if cell:
            return progress
        known = {c.key for c in progress.world.cells}
        if not any(n in known for n in neighbors(p)):
            raise ValueError("Можно открыть только соседнюю клетку тумана")
        result = progress.model_copy(deep=True)
        result.world.cells.append(generate_cell(progress.world, p))
        return result
    if not cell or cell.building:
        raise ValueError("Участок недоступен для изменения леса")
    result = progress.model_copy(deep=True)
    if kind == "chopForest":
        if cell.type != "forest":
            raise ValueError("На участке нет леса")
        next(c for c in result.world.cells if c.key == p).type = "grass"
    elif kind == "plantForest":
        if cell.type != "grass" or any(s.key == p for s in progress.saplings):
            raise ValueError("Саженец здесь посадить нельзя")
        result.saplings.append(
            Sapling(q=p[0], r=p[1], plantedAt=now, growthDurationMs=growth_duration_ms)
        )
    else:
        raise ValueError("Неизвестное действие")
    return GameProgress.model_validate(result.model_dump())
