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


class ResultQuestion(QuestionPrompt):
    answer: AnswerResponse | None = None


class QuestionsResponse(Model):
    shiftId: ShiftId
    questions: tuple[Question, ...]


QuestionBank = dict[ShiftId, tuple[Question, ...]]

QUESTION_BANK: QuestionBank = TypeAdapter(QuestionBank).validate_json(
    Path(__file__).with_name("question_bank.json").read_bytes()
)
