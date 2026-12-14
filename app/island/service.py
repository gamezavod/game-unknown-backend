from json import dumps
from uuid import UUID, uuid4

from app.island.balance import DAY_MS, PLANS, RESOURCE_IDS, SPECIALTIES, STAGES, TOPICS
from app.island.economy import (
    accepted,
    forest_bonus,
    measurements,
    refresh,
    stage_for,
    topic_status,
    water,
)
from app.island.state import (
    BuildingState,
    IslandEvent,
    IslandState,
    Metrics,
    Move,
    Observation,
    Research,
    ResearchAnswer,
    SettlementCommand,
    Specialty,
    Stage,
    TechnologyId,
    VersionCommand,
)
from app.match3.service import Context, Match3Error, Match3Service
from app.match3.state import ResourceId, Resources, Warehouse
from app.models import Match3ReceiptRow
from app.world.service import WorldError, wire
from app.world.state import Cell, Model, Natural, Position, StructureType, Terrain


class BuildingView(BuildingState):
    id: str
    name: str
    maxWorkers: int
    housing: int
    shiftId: str | None
    shiftMoves: int | None


class PlanView(Model):
    buildingType: StructureType
    name: str
    cost: dict[ResourceId, int]
    terrain: tuple[Terrain, ...]
    reason: str | None


class ApplicantView(Model):
    specialty: Specialty
    name: str
    benefit: str
    status: str
    residenceId: str | None
    reason: str | None


class SettlementView(Model):
    serverSavedAt: Natural
    warehouse: Warehouse
    metrics: Metrics
    housing: Natural
    freeWorkers: Natural
    waterSupply: Natural
    stage: Stage
    nextPopulation: int | None
    nextHappiness: int | None
    nextPollution: int | None
    buildings: list[BuildingView]
    catalog: list[PlanView]
    applicants: list[ApplicantView]


class TechnologyView(Model):
    id: TechnologyId
    name: str
    status: str
    reason: str | None
    cost: dict[ResourceId, int]
    durationMs: int
    startedAt: int | None
    finishesAt: int | None
    acceleratedAt: int | None


class TechnologiesView(Model):
    serverSavedAt: Natural
    serverNow: Natural
    warehouse: Warehouse
    technologies: list[TechnologyView]


class QuestionView(Model):
    questionId: str
    question: str
    answers: tuple[str, str, str]


class AnswerView(Model):
    correct: bool
    correctAnswer: str
    explanation: str
    state: TechnologiesView


class StatisticsView(Model):
    currentDay: int
    current: Metrics
    days: list[Observation]
    unreadDay: int | None


class IslandService:
    def __init__(self, shifts: Match3Service) -> None:
        self.shifts = shifts

    def context(self, player: UUID) -> tuple[Context, IslandState]:
        ctx = self.shifts.context(player)
        state = ctx.profile.island
        assert state is not None
        return ctx, state

    def receipt(
        self, ctx: Context, key: str, operation: str, body: Model
    ) -> tuple[str, str, dict[str, object] | None]:
        key = f"island:{key}"
        fingerprint = self.shifts.fingerprint(operation, body.model_dump(mode="json"))
        previous = self.shifts.repo.receipt(ctx.world_row.player_id, key)
        if previous and previous.fingerprint != fingerprint:
            raise Match3Error(
                409, "idempotency_conflict", "Ключ уже использован для другого действия"
            )
        return key, fingerprint, previous.response if previous else None

    def commit(self, ctx: Context) -> None:
        self.shifts.repo.db.commit()

    def finish(
        self,
        ctx: Context,
        receipt: tuple[str, str, object],
        response: Model | None = None,
    ) -> None:
        key, fingerprint, _ = receipt
        self.shifts.repo.db.add(
            Match3ReceiptRow(
                player_id=ctx.world_row.player_id,
                key=key,
                fingerprint=fingerprint,
                response=response.model_dump(mode="json") if response else {},
            )
        )
        self.commit(ctx)

    def check_stamp(
        self, ctx: Context, body: SettlementCommand | ResearchAnswer | int
    ) -> None:
        expected = body if isinstance(body, int) else body.expectedServerSavedAt
        if ctx.saved.serverSavedAt != expected:
            current = wire(ctx.saved, ctx.world_row.player_id)
            self.commit(ctx)
            raise WorldError(409, "Данные острова обновились", current)

    @staticmethod
    def charge(stock: Resources, cost: dict[ResourceId, int]) -> None:
        if any(stock.amount(resource) < amount for resource, amount in cost.items()):
            raise Match3Error(
                409, "insufficient_resources", "На складе не хватает ресурсов"
            )
        for resource, amount in cost.items():
            stock.put(resource, stock.amount(resource) - amount)

    @staticmethod
    def plan_cost(kind: StructureType, state: IslandState) -> dict[ResourceId, int]:
        cost = PLANS[kind].cost
        return (
            {resource: amount * 9 // 10 for resource, amount in cost.items()}
            if accepted(state, "architect")
            else cost
        )

    @staticmethod
    def plan_reason(
        kind: StructureType, ctx: Context, state: IslandState, stage: Stage
    ) -> str | None:
        technology = PLANS[kind].technology
        if (
            technology
            and topic_status(state, stage, technology, ctx.world_row.last_seen_at)
            != "done"
        ):
            return "technology_required"
        if kind in ("coal", "mine", "park") and stage == "camp":
            return "stage_required"
        return None

    @staticmethod
    def residences(state: IslandState) -> list[str]:
        taken = {
            a.residenceId for a in state.applications.values() if a.status == "accepted"
        }
        return sorted(
            key
            for key, b in state.buildings.items()
            if b.buildingType == "residence" and key not in taken
        )

    @staticmethod
    def free_workers(state: IslandState) -> int:
        return sum(b.residents - b.workers for b in state.buildings.values())

    def settlement_view(self, ctx: Context, state: IslandState) -> SettlementView:
        stats = measurements(
            state, ctx.profile, ctx.saved.progress.world, ctx.world_row.last_seen_at
        )
        stage = stage_for(stats)
        index = next(i for i, step in enumerate(STAGES) if step[0] == stage)
        goal = STAGES[index + 1] if index + 1 < len(STAGES) else None

        def shift_moves(building: BuildingState) -> int | None:
            shift = PLANS[building.buildingType].shift
            if not shift:
                return None
            bonus = (
                forest_bonus(ctx.saved.progress.world, building)
                if shift == "sawmill"
                else 0
            )
            return self.shifts.shift_moves(
                ctx.profile, shift, building.workers, bonus
            ).total

        assert ctx.saved.serverSavedAt is not None
        return SettlementView(
            serverSavedAt=int(ctx.saved.serverSavedAt),
            warehouse=self.shifts.warehouse(ctx.profile),
            metrics=stats,
            housing=sum(PLANS[b.buildingType].homes for b in state.buildings.values()),
            freeWorkers=max(0, self.free_workers(state)),
            waterSupply=water(state),
            stage=stage,
            nextPopulation=goal[1] if goal else None,
            nextHappiness=goal[2] if goal and goal[2] else None,
            nextPollution=goal[3] if goal and goal[3] < 100 else None,
            buildings=[
                BuildingView(
                    **b.model_dump(),
                    id=key,
                    name=PLANS[b.buildingType].label,
                    maxWorkers=PLANS[b.buildingType].jobs,
                    housing=PLANS[b.buildingType].homes,
                    shiftId=PLANS[b.buildingType].shift,
                    shiftMoves=shift_moves(b),
                )
                for key, b in state.buildings.items()
            ],
            catalog=[
                PlanView(
                    buildingType=kind,
                    name=plan.label,
                    terrain=plan.terrain,
                    cost=self.plan_cost(kind, state),
                    reason=self.plan_reason(kind, ctx, state, stage),
                )
                for kind, plan in PLANS.items()
                if kind != "townHall"
            ],
            applicants=[
                ApplicantView(
                    specialty=specialty,
                    name=SPECIALTIES[specialty][0],
                    benefit=SPECIALTIES[specialty][1],
                    status=a.status,
                    residenceId=a.residenceId,
                    reason="residence_required"
                    if (
                        specialty != "archaeologist"
                        and a.status == "pending"
                        and not self.residences(state)
                    )
                    else None,
                )
                for specialty, a in state.applications.items()
            ],
        )

    def settlement(self, player: UUID) -> SettlementView:
        ctx, state = self.context(player)
        response = self.settlement_view(ctx, state)
        self.commit(ctx)
        return response

    @staticmethod
    def destination(ctx: Context, position: Position, kind: StructureType) -> Cell:
        progress = ctx.saved.progress
        cell = next((c for c in progress.world.cells if c.key == position.key), None)
        if (
            cell is None
            or cell.building is not None
            or cell.type not in PLANS[kind].terrain
        ):
            raise Match3Error(
                422,
                "invalid_placement",
                "Выберите открытый свободный участок подходящей местности",
            )
        if any(sapling.key == position.key for sapling in progress.saplings):
            raise Match3Error(
                422, "invalid_placement", "На этом участке растёт саженец"
            )
        return cell

    @staticmethod
    def place(cell: Cell, kind: StructureType, level: int = 1) -> None:
        cell.building = PLANS[kind].model
        cell.structureType = kind if cell.building != kind else None
        cell.buildingLevel = level

    def move(self, ctx: Context, state: IslandState, action: Move) -> None:
        building = state.buildings.get(action.buildingId)
        if building is None or building.buildingType == "townHall":
            raise Match3Error(422, "invalid_building", "Эту постройку нельзя перенести")
        destination = self.destination(ctx, action.position, building.buildingType)
        source = next(
            c for c in ctx.saved.progress.world.cells if c.key == building.position.key
        )
        self.place(destination, building.buildingType, source.buildingLevel or 1)
        source.building = source.structureType = source.buildingLevel = None
        building.position = action.position

    def settlement_command(
        self, player: UUID, body: SettlementCommand, key: str
    ) -> SettlementView:
        ctx, state = self.context(player)
        receipt = self.receipt(ctx, key, "settlement", body)
        if receipt[2] is not None:
            response = self.settlement_view(ctx, state)
            self.commit(ctx)
            return response
        self.check_stamp(ctx, body)
        action = body.action
        event: IslandEvent | None = None
        if action.type == "build":
            kind = action.buildingType
            stats = measurements(
                state, ctx.profile, ctx.saved.progress.world, ctx.world_row.last_seen_at
            )
            reason = self.plan_reason(kind, ctx, state, stage_for(stats))
            if reason or kind == "townHall":
                raise Match3Error(
                    409, reason or "invalid_building", "Постройка пока недоступна"
                )
            cell = self.destination(ctx, action.position, kind)
            self.charge(ctx.profile.stock, self.plan_cost(kind, state))
            self.place(cell, kind)
            state.buildings[str(uuid4())] = BuildingState(
                buildingType=kind, position=action.position
            )
            for resource in RESOURCE_IDS:
                ctx.profile.limits.put(
                    resource, ctx.profile.limits.amount(resource) + PLANS[kind].storage
                )
            event = IslandEvent(
                code="built", text=f"Новая постройка: {PLANS[kind].label}."
            )
        elif action.type == "move":
            self.move(ctx, state, action)
        elif action.type == "workers" or action.type == "moveIn":
            building = state.buildings.get(action.buildingId)
            if building is None:
                raise Match3Error(404, "invalid_building", "Постройка не найдена")
            plan = PLANS[building.buildingType]
            if action.type == "workers":
                if not plan.jobs or action.count > min(
                    plan.jobs, max(0, self.free_workers(state)) + building.workers
                ):
                    raise Match3Error(
                        409, "workers_unavailable", "Недостаточно свободных работников"
                    )
                building.workers = action.count
            else:
                if not plan.homes:
                    raise Match3Error(
                        422, "not_a_home", "В этой постройке нельзя поселить жителей"
                    )
                building.moveIn = action.enabled
        else:
            applicant = state.applications.get(action.specialty)
            if applicant is None or applicant.status != "pending":
                raise Match3Error(
                    409, "application_unavailable", "Заявка уже обработана"
                )
            if action.decision == "accept":
                if action.specialty != "archaeologist":
                    residences = self.residences(state)
                    if not residences:
                        raise Match3Error(
                            409, "residence_required", "Нужна свободная резиденция"
                        )
                    applicant.residenceId = residences[0]
                applicant.status = "accepted"
            elif action.decision == "refuse":
                applicant.status = "refused"
                applicant.availableAt = ctx.world_row.last_seen_at + DAY_MS
        if event:
            state.pendingEvent = event
        refresh(
            ctx.profile, ctx.saved.progress.world, state, ctx.world_row.last_seen_at
        )
        self.shifts.persist_world(ctx)
        response = self.settlement_view(ctx, state)
        self.finish(ctx, receipt)
        return response

    def technologies_view(self, ctx: Context, state: IslandState) -> TechnologiesView:
        now = ctx.world_row.last_seen_at
        stage = stage_for(
            measurements(state, ctx.profile, ctx.saved.progress.world, now)
        )
        views = []
        for technology, topic in TOPICS.items():
            status = topic_status(state, stage, technology, now)
            research = state.researches.get(technology)
            reason = None
            if status == "locked":
                reason = (
                    "stage_required" if technology == "hydro" else "previous_required"
                )
            elif status == "ready" and any(
                ctx.profile.stock.amount(resource) < amount
                for resource, amount in topic.cost.items()
            ):
                reason = "insufficient_resources"
            views.append(
                TechnologyView(
                    id=technology,
                    name=topic.name,
                    durationMs=topic.minutes * 60_000,
                    status=status,
                    reason=reason,
                    cost=topic.cost,
                    startedAt=research.startedAt if research else None,
                    finishesAt=research.finishesAt if research else None,
                    acceleratedAt=research.acceleratedAt if research else None,
                )
            )
        assert ctx.saved.serverSavedAt is not None
        return TechnologiesView(
            serverSavedAt=int(ctx.saved.serverSavedAt),
            serverNow=now,
            warehouse=self.shifts.warehouse(ctx.profile),
            technologies=views,
        )

    def technologies(self, player: UUID) -> TechnologiesView:
        ctx, state = self.context(player)
        response = self.technologies_view(ctx, state)
        self.commit(ctx)
        return response

    def start_research(
        self, player: UUID, technology: TechnologyId, expected: int, key: str
    ) -> TechnologiesView:
        ctx, state = self.context(player)
        receipt = self.receipt(
            ctx,
            key,
            f"start:{technology}",
            VersionCommand(expectedServerSavedAt=expected),
        )
        if receipt[2] is not None:
            response = self.technologies_view(ctx, state)
            self.commit(ctx)
            return response
        self.check_stamp(ctx, expected)
        current = next(
            view
            for view in self.technologies_view(ctx, state).technologies
            if view.id == technology
        )
        if current.status != "ready" or current.reason:
            raise Match3Error(
                409,
                current.reason or "research_unavailable",
                "Исследование пока недоступно",
            )
        self.charge(ctx.profile.stock, current.cost)
        now = ctx.world_row.last_seen_at
        state.researches[technology] = Research(
            startedAt=now, finishesAt=now + current.durationMs
        )
        self.shifts.persist_world(ctx)
        response = self.technologies_view(ctx, state)
        self.finish(ctx, receipt)
        return response

    @staticmethod
    def research_for_question(state: IslandState, technology: TechnologyId) -> Research:
        research = state.researches.get(technology)
        if research is None:
            raise Match3Error(
                409, "research_unavailable", "Сначала начните исследование"
            )
        return research

    @staticmethod
    def question_for(technology: TechnologyId, research: Research) -> QuestionView:
        topic = TOPICS[technology]
        return QuestionView(
            questionId=f"{technology}:{research.startedAt}",
            question=topic.question,
            answers=topic.answers,
        )

    def question(self, player: UUID, technology: TechnologyId) -> QuestionView:
        ctx, state = self.context(player)
        research = self.research_for_question(state, technology)
        if (
            research.finishesAt <= ctx.world_row.last_seen_at
            or research.acceleratedAt is not None
        ):
            raise Match3Error(409, "research_unavailable", "Ускорение уже недоступно")
        question = self.question_for(technology, research)
        self.commit(ctx)
        return question

    def answer(
        self, player: UUID, technology: TechnologyId, body: ResearchAnswer, key: str
    ) -> AnswerView:
        ctx, state = self.context(player)
        receipt = self.receipt(ctx, key, f"answer:{technology}", body)
        if receipt[2] is not None:
            cached = AnswerView.model_validate_json(dumps(receipt[2]))
            response = cached.model_copy(
                update={"state": self.technologies_view(ctx, state)}
            )
            self.commit(ctx)
            return response
        self.check_stamp(ctx, body)
        research = self.research_for_question(state, technology)
        now = ctx.world_row.last_seen_at
        if (
            research.finishesAt <= now
            or research.acceleratedAt is not None
            or body.questionId != self.question_for(technology, research).questionId
        ):
            raise Match3Error(409, "research_unavailable", "Ускорение уже недоступно")
        topic = TOPICS[technology]
        correct = body.answerNumber == topic.correct
        if correct:
            research.acceleratedAt = now
            research.finishesAt = now + (research.finishesAt - now + 1) // 2
            self.shifts.persist_world(ctx)
        result = AnswerView(
            correct=correct,
            correctAnswer=topic.answers[topic.correct - 1],
            explanation=topic.explanation,
            state=self.technologies_view(ctx, state),
        )
        self.finish(ctx, receipt, result)
        return result

    def statistics(self, player: UUID, seen: int | None = None) -> StatisticsView:
        ctx, state = self.context(player)
        if seen is not None and state.unreadDay is not None and seen == state.unreadDay:
            state.unreadDay = None
            ctx.profile_row.data = ctx.profile.model_dump(mode="json")
        now = ctx.world_row.last_seen_at
        result = StatisticsView(
            currentDay=(now - state.startedAt) // DAY_MS + 1,
            current=measurements(state, ctx.profile, ctx.saved.progress.world, now),
            days=state.observations,
            unreadDay=state.unreadDay,
        )
        self.commit(ctx)
        return result
