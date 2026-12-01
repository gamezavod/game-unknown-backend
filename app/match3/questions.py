from pathlib import Path
from typing import Literal

from pydantic import TypeAdapter

from app.match3.state import ShiftId, Warehouse
from app.world.state import Model, Timestamp


class QuestionPrompt(Model):
    id: str
    question: str
    answers: tuple[str, str, str]


class Question(QuestionPrompt):
    correctAnswerNumber: Literal[1, 2, 3]
    explanation: str


class QuestionAnswer(Model):
    questionId: str
    answerNumber: Literal[1, 2, 3]


class AnswerResponse(Model):
    correct: bool
    correctAnswer: str
    explanation: str
    extraBonus: int
    totalBonus: int
    credited: int
    overflow: int
    warehouse: Warehouse
    serverSavedAt: Timestamp
    drainedCells: int = 0
    floodedCount: int | None = None


class ResultQuestion(QuestionPrompt):
    answer: AnswerResponse | None = None


class QuestionsResponse(Model):
    shiftId: ShiftId
    questions: tuple[Question, ...]


QuestionBank = dict[ShiftId, tuple[Question, ...]]

QUESTION_BANK: QuestionBank = TypeAdapter(QuestionBank).validate_json(
    Path(__file__).with_name("question_bank.json").read_bytes()
)

LEGACY_DRAIN_QUESTION = Question(
    id="drain-01",
    question="Насос откачал 12 вёдер за 3 минуты. Сколько вёдер за минуту?",
    answers=("3 ведра", "4 ведра", "6 вёдер"),
    correctAnswerNumber=2,
    explanation="12 ÷ 3 = 4. За минуту насос откачивает 4 ведра.",
)

DRAIN_QUESTIONS = TypeAdapter(tuple[Question, ...]).validate_json(
    Path(__file__).with_name("flood_question_bank.json").read_bytes()
) + (LEGACY_DRAIN_QUESTION,)
DRAIN_QUESTIONS_BY_ID = {card.id: card for card in DRAIN_QUESTIONS}
