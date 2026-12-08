from dataclasses import dataclass

from app.island.state import Specialty, Stage, TechnologyId
from app.match3.state import ResourceId, ShiftId
from app.world.state import Building, StructureType, Terrain

HOUR_MS = 3_600_000
DAY_MS = 24 * HOUR_MS
STAGES: tuple[tuple[Stage, int, int, int], ...] = (
    ("camp", 0, 0, 100),
    ("village", 10, 0, 100),
    ("settlement", 25, 0, 100),
    ("city", 50, 55, 60),
    ("ecoCity", 80, 75, 25),
)
RESOURCE_IDS: tuple[ResourceId, ...] = ("wood", "food", "stone", "iron")


@dataclass(frozen=True)
class Plan:
    label: str
    model: Building
    cost: dict[ResourceId, int]
    terrain: tuple[Terrain, ...] = ("grass",)
    technology: TechnologyId | None = None
    homes: int = 0
    jobs: int = 0
    storage: int = 0
    shift: ShiftId | None = None


PLANS: dict[StructureType, Plan] = {
    "townHall": Plan("Ратуша", "townHall", {}),
    "home": Plan("Дом", "home", {"wood": 40, "stone": 20}, homes=10),
    "warehouse": Plan("Склад", "warehouse", {"wood": 50, "stone": 30}, storage=200),
    "residence": Plan("Резиденция", "home", {"wood": 140, "stone": 80}),
    "lumbermill": Plan(
        "Лесопилка", "lumbermill", {"wood": 35, "stone": 15}, jobs=3, shift="sawmill"
    ),
    "farm": Plan("Ферма", "farm", {"wood": 30, "stone": 15}, jobs=3, shift="farm"),
    "quarry": Plan(
        "Каменоломня",
        "warehouse",
        {"wood": 30},
        ("grass", "rock"),
        jobs=3,
        shift="quarry",
    ),
    "mine": Plan(
        "Рудник",
        "warehouse",
        {"wood": 40, "stone": 30},
        ("grass", "rock"),
        jobs=3,
        shift="mine",
    ),
    "waterworks": Plan(
        "Водокачка", "warehouse", {"wood": 25, "stone": 15}, ("grass", "coast"), jobs=3
    ),
    "coal": Plan("Угольная станция", "warehouse", {"wood": 40, "stone": 30}),
    "wind": Plan("Ветряк", "lumbermill", {"wood": 25, "iron": 15}, technology="wind"),
    "solar": Plan(
        "Солнечная панель", "warehouse", {"stone": 20, "iron": 15}, technology="solar"
    ),
    "battery": Plan(
        "Аккумулятор", "warehouse", {"stone": 15, "iron": 15}, technology="battery"
    ),
    "hydro": Plan(
        "ГЭС", "warehouse", {"stone": 60, "iron": 40}, ("river",), technology="hydro"
    ),
    "recycling": Plan(
        "Центр переработки",
        "warehouse",
        {"wood": 35, "iron": 15},
        technology="recycling",
        jobs=3,
    ),
    "park": Plan("Парк", "farm", {"wood": 20, "stone": 10}),
}
SPECIALTIES: dict[Specialty, tuple[str, str]] = {
    "archaeologist": ("Марк", "Открывает раскопки"),
    "agronomist": ("Ника", "Добавляет ходы в сменах на ферме"),
    "architect": ("Лина", "Снижает стоимость строительства"),
}


@dataclass(frozen=True)
class Topic:
    name: str
    minutes: int = 0
    stone: int = 0
    iron: int = 0
    previous: TechnologyId | None = None
    question: str = ""
    answers: tuple[str, str, str] = ("", "", "")
    correct: int = 1
    explanation: str = ""

    @property
    def cost(self) -> dict[ResourceId, int]:
        return {"stone": self.stone, "iron": self.iron}


TOPICS: dict[TechnologyId, Topic] = {
    "forest": Topic("Посадка леса"),
    "wind": Topic(
        "Энергия ветра",
        20,
        10,
        5,
        question="Что заставляет вращаться лопасти ветряка?",
        answers=("Топливо", "Ветер", "Аккумулятор"),
        correct=2,
        explanation=(
            "Поток воздуха вращает лопасти. "
            "Генератор превращает движение в электричество."
        ),
    ),
    "solar": Topic(
        "Солнечная энергия",
        30,
        20,
        5,
        "wind",
        "Что панель превращает в электричество?",
        ("Солнечный свет", "Ветер", "Тепло от огня"),
        explanation="Фотоэлементы преобразуют свет в электричество.",
    ),
    "battery": Topic(
        "Накопление энергии",
        25,
        10,
        5,
        "solar",
        "Что делает аккумулятор?",
        ("Создаёт энергию", "Делает солнечный свет", "Сохраняет энергию на потом"),
        3,
        "Аккумулятор запасает энергию, чтобы отдать её позже.",
    ),
    "hydro": Topic(
        "Гидроэнергия",
        40,
        35,
        15,
        question="Что вращает турбину ГЭС?",
        answers=("Ветер", "Течение воды", "Уголь"),
        correct=2,
        explanation="Поток воды приводит в движение турбину гидроэлектростанции.",
    ),
    "recycling": Topic(
        "Переработка",
        15,
        15,
        5,
        question="Что попробовать перед переработкой?",
        answers=("Использовать вещь ещё раз", "Смешать весь мусор", "Выбросить вещь"),
        explanation=(
            "Повторное использование продлевает жизнь вещи "
            "и сокращает количество отходов."
        ),
    ),
}
