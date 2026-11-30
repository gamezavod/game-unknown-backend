from fastapi import APIRouter

from app.facts.data import FACTS
from app.facts.schemas import FactResponse

router = APIRouter(tags=["Познавательные факты"])


@router.get("/facts", response_model=list[FactResponse])
def get_facts() -> list[FactResponse]:
    return list(FACTS)
