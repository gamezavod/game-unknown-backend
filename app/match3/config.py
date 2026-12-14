"""Цели и фишки смен. Ходы добывающих зданий рассчитывает Match3Service."""

from app.match3.state import Profile, Resources, Rules, ShiftId

PLAN_BONUS = 5
TRIPLED_BONUS = 3 * PLAN_BONUS


def worker_moves(workers: int) -> int:
    return 10 + 5 * workers if workers else 0


RULES: dict[ShiftId, Rules] = {
    "sawmill": Rules(
        shiftId="sawmill",
        title="Лесопилка",
        resourceId="wood",
        mainChip="log",
        chips=["log", "tree", "leaf", "acorn", "mushroom"],
        target=30,
        bonus=PLAN_BONUS,
        moves=worker_moves(1),
        charges=1,
        requiredWorkers=1,
    ),
    "farm": Rules(
        shiftId="farm",
        title="Ферма",
        resourceId="food",
        mainChip="wheat",
        chips=["wheat", "carrot", "apple", "sunflower", "pumpkin"],
        target=30,
        bonus=PLAN_BONUS,
        moves=worker_moves(1),
        charges=0,
        requiredWorkers=1,
    ),
    "quarry": Rules(
        shiftId="quarry",
        title="Каменоломня",
        resourceId="stone",
        mainChip="rock",
        chips=["rock", "sand", "brick", "crystal", "clay"],
        target=30,
        bonus=PLAN_BONUS,
        moves=worker_moves(1),
        charges=0,
        requiredWorkers=1,
    ),
    "mine": Rules(
        shiftId="mine",
        title="Рудник",
        resourceId="iron",
        mainChip="ore",
        chips=["ore", "gem", "lantern", "pickaxe", "gear"],
        target=30,
        bonus=PLAN_BONUS,
        moves=worker_moves(1),
        charges=0,
        requiredWorkers=1,
    ),
    "dig": Rules(
        shiftId="dig",
        title="Раскопки",
        resourceId=None,
        mainChip="rock",
        chips=["rock", "brick", "sprout", "autumn"],
        target=1,
        bonus=PLAN_BONUS,
        moves=20,
        charges=0,
        requiredWorkers=0,
    ),
}


def new_profile() -> Profile:
    return Profile(
        stock=Resources(wood=120, food=80, stone=60, iron=0),
        limits=Resources(wood=200, food=200, stone=200, iron=200),
        workers={key: 0 for key in RULES},
        energy={key: False for key in RULES},
    )
