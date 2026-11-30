from pathlib import Path
from typing import Literal

from pydantic import TypeAdapter

from app.match3.state import ShiftId
from app.world.state import Model


class Question(Model):
    id: str
    question: str
    answers: tuple[str, str, str]
    correctAnswerNumber: Literal[1, 2, 3]
    explanation: str


class QuestionsResponse(Model):
    shiftId: ShiftId
    questions: tuple[Question, ...]


QuestionBank = dict[ShiftId, tuple[Question, ...]]

QUESTION_BANK: QuestionBank = TypeAdapter(QuestionBank).validate_json(
    Path(__file__).with_name("question_bank.json").read_bytes()
)
