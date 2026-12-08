from typing import Annotated, Literal

from pydantic import Field

from app.world.state import Model, Natural, Position, StructureType

TechnologyId = Literal["wind", "solar", "battery", "hydro", "forest", "recycling"]
Stage = Literal["camp", "village", "settlement", "city", "ecoCity"]
Specialty = Literal["archaeologist", "agronomist", "architect"]


class BuildingState(Model):
    buildingType: StructureType
    position: Position
    workers: Natural = 0
    residents: Natural = 0
    moveIn: bool = True


class Applicant(Model):
    status: Literal["pending", "accepted", "refused"] = "pending"
    residenceId: str | None = None
    availableAt: Natural = 0


class Research(Model):
    startedAt: Natural
    finishesAt: Natural
    acceleratedAt: Natural | None = None


class Metrics(Model):
    population: Natural
    energyProduced: Natural
    energyUsed: Natural
    pollution: Natural
    happiness: Natural


class IslandEvent(Model):
    code: str
    text: str


class Observation(Model):
    day: Natural
    metrics: Metrics
    event: IslandEvent | None = None


class IslandState(Model):
    startedAt: Natural
    advancedAt: Natural
    buildings: dict[str, BuildingState] = Field(default_factory=dict)
    applications: dict[Specialty, Applicant] = Field(default_factory=dict)
    researches: dict[TechnologyId, Research] = Field(default_factory=dict)
    charge: Natural = 0
    observations: list[Observation] = Field(default_factory=list)
    pendingEvent: IslandEvent | None = None
    unreadDay: Natural | None = None


class Build(Model):
    type: Literal["build"]
    buildingType: StructureType
    position: Position


class Move(Model):
    type: Literal["move"]
    buildingId: str
    position: Position


class Workers(Model):
    type: Literal["workers"]
    buildingId: str
    count: Annotated[int, Field(ge=0, le=3)]


class MoveIn(Model):
    type: Literal["moveIn"]
    buildingId: str
    enabled: bool


class Decide(Model):
    type: Literal["decide"]
    specialty: Specialty
    decision: Literal["accept", "later", "refuse"]


class SettlementCommand(Model):
    expectedServerSavedAt: Natural
    action: Annotated[
        Build | Move | Workers | MoveIn | Decide, Field(discriminator="type")
    ]


class VersionCommand(Model):
    expectedServerSavedAt: Natural


class ResearchAnswer(VersionCommand):
    questionId: str
    answerNumber: Annotated[int, Field(ge=1, le=3)]


class ReadEvent(Model):
    day: Annotated[int, Field(ge=1)]
